"""matrix_nowplaying - show what you're playing in your MSC4426 status."""

import asyncio
import enum
import json
import os
import tomllib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Self

import aiofiles
import aiofiles.os
from dbus_fast import Message, MessageType
from dbus_fast.aio import MessageBus
from nio import AsyncClient, LoginResponse
from nio.api import Api
from nio.client.async_client import logged_in_async
from nio.responses import ErrorResponse, Response

# Unfortunately our Matrix client library does not support the profile status
# field API directly, so we have to define it ourselves:


@dataclass
class ProfileGetFieldResponse(Response):
    key: str | None
    value: str | dict | None

    @classmethod
    def from_dict(cls, parsed_dict):
        if parsed_dict:
            key, value = list(parsed_dict.items())[0]
        else:
            key = None
            value = None

        return cls(key=key, value=value)


class ProfileGetFieldError(ErrorResponse):
    pass


class ProfileSetFieldResponse(Response):
    @classmethod
    def from_dict(cls, parsed_dict: dict[Any, Any]):
        return cls()


class ProfileSetFieldError(ErrorResponse):
    pass


class ProfileDeleteFieldResponse(Response):
    @classmethod
    def from_dict(cls, parsed_dict: dict[Any, Any]):
        return cls()


class ProfileDeleteFieldError(ErrorResponse):
    pass


class NioAsyncClient(AsyncClient):
    """matrix-nio AsyncClient extended with set_profile_field method."""

    @logged_in_async
    async def get_profile_field(self, key: str):
        """Get a field on the user's profile."""

        def _api_profile_get_field(access_token: str, user_id: str, key: str):
            query_parameters = {"access_token": access_token}
            path = ["profile", user_id, key]

            return "GET", Api._build_path(path, query_parameters), None

        method, path, data = _api_profile_get_field(
            self.access_token, self.user_id, key
        )

        return await self._send(
            ProfileGetFieldResponse,
            method,
            path,
            data,
        )

    @logged_in_async
    async def set_profile_field(self, key: str, value: str | dict):
        """Set a field on the user's profile."""

        def _api_profile_set_field(
            access_token: str, user_id: str, key: str, value: str | dict
        ):
            query_parameters = {"access_token": access_token}
            content = {key: value}
            path = ["profile", user_id, key]

            return "PUT", Api._build_path(path, query_parameters), Api.to_json(content)

        method, path, data = _api_profile_set_field(
            self.access_token, self.user_id, key, value
        )

        return await self._send(
            ProfileSetFieldResponse,
            method,
            path,
            data,
        )

    @logged_in_async
    async def delete_profile_field(self, key: str):
        """Delete a field on the user's profile."""

        def _api_profile_delete_field(access_token: str, user_id: str, key: str):
            query_parameters = {"access_token": access_token}
            path = ["profile", user_id, key]

            return "DELETE", Api._build_path(path, query_parameters), None

        method, path, data = _api_profile_delete_field(
            self.access_token, self.user_id, key
        )

        return await self._send(
            ProfileDeleteFieldResponse,
            method,
            path,
            data,
        )


# -- Proper app code starts below ^^ --


AsyncFuncType = Callable[..., Awaitable[Any]]


# TODO: Change to m.status once MSC4426 gets accepted :)
# STATUS_FIELD = "m.status"
STATUS_FIELD = "org.matrix.msc4426.status"


def log(message: str):
    """Print a message."""
    print(message)


class PlaybackStatus(enum.StrEnum):
    PLAYING = "Playing"
    PAUSED = "Paused"
    STOPPED = "Stopped"


@dataclass
class Metadata:
    """Metadata, as returned by MPRIS."""

    # For reference, see https://wiki.freedesktop.org/Specifications/mpris-spec/metadata

    mpris_trackid: str | None = None
    length: int | None = None
    art_url: str | None = None

    album: str | None = None
    album_artist: list[str] | None = None
    artist: list[str] | None = None
    as_text: str | None = None
    audio_bpm: int | None = None
    auto_rating: float | None = None
    comment: list[str] | None = None
    composer: list[str] | None = None
    content_created: list[str] | None = None
    disc_number: int | None = None
    first_used: str | None = None
    genre: list[str] | None = None
    last_used: str | None = None
    lyricist: list[str] | None = None
    title: str | None = None
    track_number: int | None = None
    url: str | None = None
    use_count: int | None = None
    user_rating: float | None = None

    METADATA_TO_FIELD: ClassVar[dict[str, str]] = {
        "mpris:trackid": "mpris_trackid",
        "mpris:length": "length",
        "mpris:artUrl": "art_url",
        "xesam:album": "album",
        "xesam:albumArtist": "album_artist",
        "xesam:artist": "artist",
        "xesam:asText": "as_text",
        "xesam:audioBPM": "audio_bpm",
        "xesam:autoRating": "auto_rating",
        "xesam:comment": "comment",
        "xesam:composer": "composer",
        "xesam:contentCreated": "content_created",
        "xesam:discNumber": "disc_number",
        "xesam:firstUsed": "first_used",
        "xesam:genre": "genre",
        "xesam:lastUsed": "last_used",
        "xesam:lyricist": "lyricist",
        "xesam:title": "title",
        "xesam:trackNumber": "track_number",
        "xesam:url": "url",
        "xesam:useCount": "use_count",
        "xesam:userRating": "user_rating",
    }

    @classmethod
    def from_variant(cls, variant):
        """Convert a Variant received from the Metadata property to a Metadata object."""

        data = {}

        for key, value in variant.value.items():
            if key in cls.METADATA_TO_FIELD:
                data[cls.METADATA_TO_FIELD[key]] = value.value

        return cls(**data)

    @classmethod
    def from_variant_dict(cls, variant_dict: dict):
        """Convert a Variant converted to a dict received from the Metadata property to a Metadata object."""

        data = {}

        for key, value in variant_dict.items():
            if key in cls.METADATA_TO_FIELD:
                data[cls.METADATA_TO_FIELD[key]] = value.value

        return cls(**data)


async def get_config_path() -> Path:
    """Return the path to the configuration file."""

    return Path.cwd() / "config.toml"


async def get_state_path() -> Path:
    """Return the path to the state file."""

    env_val = os.environ.get("XDG_STATE_HOME", "")
    path = Path(env_val)
    if not path.is_absolute():
        path = Path.home() / ".local" / "state"

    path_basedir = path / "matrix_nowplaying"

    if not await aiofiles.os.path.exists(path_basedir):
        await aiofiles.os.makedirs(path_basedir)

    return path_basedir / "state.json"


class MatrixClient:
    """Wrapper class to contain Matrix client info."""

    def __init__(self, client: NioAsyncClient):
        """Initialize the Client class."""
        self.client = client

    async def close(self):
        """Close the client."""
        await self.client.close()

    @classmethod
    async def new_from_config(cls, config: dict) -> Self:
        """Create a new Client from the given login information."""

        state_path = await get_state_path()

        state = {}

        if await aiofiles.os.path.exists(state_path):
            async with aiofiles.open(state_path) as state_file:
                state = json.loads(await state_file.read())

        if state:
            client = NioAsyncClient(
                homeserver=config["account"]["homeserver"],
                user=state["user_id"],
                device_id=state["device_id"],
            )

            client.user_id = state["user_id"]
            client.device_id = state["device_id"]
            client.access_token = state["access_token"]

        else:
            client = NioAsyncClient(
                homeserver=config["account"]["homeserver"],
                user=config["account"]["user_id"],
            )
            resp = await client.login(
                config["account"]["password"], device_name="matrix_nowplaying"
            )

            if not isinstance(resp, LoginResponse):
                raise RuntimeError(f"Failed to log in, got resposnse: {resp}")

            state["access_token"] = client.access_token
            state["user_id"] = client.user_id
            state["device_id"] = client.device_id

            async with aiofiles.open(state_path, "w") as state_file:
                await state_file.write(json.dumps(state))

        return cls(client=client)

    async def get_status_and_emoji(self) -> tuple[str | None, str | None]:
        """Get the MSC4426 status and emoji fields."""
        status = await self.client.get_profile_field(STATUS_FIELD)
        if isinstance(status, ProfileGetFieldResponse) and status.value:
            status = status.value
        else:
            status = {"text": None, "emoji": None}

        return status.get("text"), status.get("emoji")

    async def set_status(self, status: str, emoji: str | None = None):
        """Set the MSC4426 status fields."""
        await self.client.set_profile_field(
            STATUS_FIELD, {"text": status, "emoji": emoji or ""}
        )

    async def delete_status(self):
        """Clear the MSC4426 status fields."""
        await self.client.delete_profile_field(STATUS_FIELD)


class PlayerWatcher:
    """Watches input from a specific media player."""

    def __init__(self, name: str, bus: MessageBus, manager: PlayerManager):
        """Initialize the PlayerWatcher."""

        self.name: str = name
        self.bus: MessageBus = bus
        self.manager: PlayerManager = manager

    async def on_metadata_change(self, metadata: Metadata):
        """Called whenever the track metadata changes."""
        log(f"PW {self.name}: Metadata changed ({metadata})")

        await self.manager.on_metadata_change(self, metadata)

    async def on_playback_status_change(self, new_state: PlaybackStatus):
        """Called whenever the playback status changes."""
        log(f"PW {self.name}: Playback status changed ({new_state})")

        await self.manager.on_playback_status_change(self, new_state)

    async def start(self):
        """Set up the PlayerWatcher."""

        self.introspection = await self.bus.introspect(
            self.name, "/org/mpris/MediaPlayer2"
        )
        self.proxy_object = self.bus.get_proxy_object(
            self.name, "/org/mpris/MediaPlayer2", self.introspection
        )
        self.interface_prop = self.proxy_object.get_interface(
            "org.freedesktop.DBus.Properties"
        )
        self.interface_player = self.proxy_object.get_interface(
            "org.mpris.MediaPlayer2.Player"
        )

        async def on_properties_changed(_name, changed, _invalidated):
            for prop_name, variant in changed.items():
                if prop_name == "Metadata":
                    await self.on_metadata_change(Metadata.from_variant(variant))
                elif prop_name == "PlaybackStatus":
                    await self.on_playback_status_change(PlaybackStatus(variant.value))

        self.interface_prop.on_properties_changed(on_properties_changed)  # ty: ignore[missing-attribute]

    async def stop(self):
        """Stop the PlayerWatcher."""
        # TODO

    async def get_metadata(self) -> Metadata:
        """Get the metadata of the currently playing track."""

        metadata = await self.interface_player.get_metadata()  # ty: ignore[missing-attribute]

        return Metadata.from_variant_dict(metadata)

    async def get_playback_status(self) -> PlaybackStatus:
        """Get the playback status."""

        playback_status = await self.interface_player.get_playback_status()  # ty: ignore[missing-attribute]

        return PlaybackStatus(playback_status)


class PlayerManager:
    """Manages running players and spawns PlayerWatchers."""

    def __init__(self, bus: MessageBus, config: dict):
        """Initialize the PlayerManager."""

        self.bus: MessageBus = bus
        self.config = config
        self.players: dict[str, PlayerWatcher] = {}
        self.callbacks: dict[str, AsyncFuncType] = {}

    async def discover_and_register_players(self):
        """Get a list of MPRIS-compatible players and register them."""

        reply = await self.bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="ListNames",
            )
        )

        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(reply.body[0])

        for name in reply.body[0]:
            if name.startswith("org.mpris.MediaPlayer2") and self.name_is_managed(name):
                self.players[name] = PlayerWatcher(name, self.bus, self)
                await self.players[name].start()

    def name_is_managed(self, name: str) -> bool:
        """Check whether the player should be watched or ignored."""

        if self.config.get("players", {}).get("allowlist"):
            return name in self.config["players"]["allowlist"]

        if self.config.get("players", {}).get("denylist"):
            return name not in self.config["players"]["denylist"]

        return True

    async def watch_players(self):
        """Set up a background task to watch for newly-appearing players."""

        introspection = await self.bus.introspect(
            "org.freedesktop.DBus", "/org/freedesktop/DBus"
        )
        proxy_object = self.bus.get_proxy_object(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", introspection
        )
        interface = proxy_object.get_interface("org.freedesktop.DBus")

        async def _on_name_owner_changed(name: str, old_owner: str, new_owner: str):
            if name.startswith("org.mpris.MediaPlayer2"):
                if name in self.players:
                    # Empty new owner = player has been destroyed
                    if not new_owner:
                        await self.players[name].stop()
                        del self.players[name]
                else:
                    # Empty old owner = player has been created
                    if (not old_owner) and self.name_is_managed(name):
                        self.players[name] = PlayerWatcher(name, self.bus, self)
                        await self.players[name].start()

        interface.on_name_owner_changed(_on_name_owner_changed)  # ty: ignore[missing-attribute]

    async def on_metadata_change(self, pw: PlayerWatcher, metadata: Metadata):
        """Called whenever the track metadata changes."""
        await self.callbacks["on_metadata_change"](pw, metadata)

    async def on_playback_status_change(
        self, pw: PlayerWatcher, new_state: PlaybackStatus
    ):
        """Called whenever the playback status changes."""
        await self.callbacks["on_playback_status_change"](pw, new_state)


class NowPlaying:
    """Main program state class."""

    bus: MessageBus
    pm: PlayerManager
    mc: MatrixClient

    last_status: str | None
    last_emoji: str | None

    prev_playback_status: PlaybackStatus | None

    def __init__(self):
        self.last_status = None
        self.last_emoji = None
        self.prev_playback_status = None

    async def main(self):
        """Main program setup and loop."""

        await self.load_config()

        # Create and start the Matrix client
        self.mc = await MatrixClient.new_from_config(self.config)

        # Get a handle to the bus
        bus = await MessageBus().connect()

        # Create and start the PlayerManager
        pm = PlayerManager(bus, self.config)
        await pm.discover_and_register_players()
        await pm.watch_players()

        pm.callbacks["on_playback_status_change"] = self.on_playback_status_change
        pm.callbacks["on_metadata_change"] = self.on_metadata_change

        log("Saving current status...")
        self.last_status, self.last_emoji = await self.mc.get_status_and_emoji()
        log(f"  {self.last_emoji} {self.last_status}")

        log("Listening to player notifications.")

        # Main loop
        await bus.wait_for_disconnect()

        await self.mc.close()
        await self.restore_last_status()

    async def load_config(self):
        """Load the config file."""

        config_path = await get_config_path()
        async with aiofiles.open(config_path) as config_file:
            self.config = tomllib.loads(await config_file.read())

    def parse_status(self, metadata: Metadata):
        """Convert from placeholder string to metadata."""

        placeholder = self.config["status"]["format"]

        for attr in Metadata.METADATA_TO_FIELD.values():
            value = getattr(metadata, attr)

            if isinstance(value, list):
                value = ", ".join(value)
            elif isinstance(value, int):
                value = str(value)
            elif value is None:
                value = "(unknown)"

            placeholder = placeholder.replace("{" + attr + "}", value)

        return placeholder

    async def set_status(self, playback_status: PlaybackStatus, metadata: Metadata):
        """Set the status from metadata and placeholder."""

        if playback_status == PlaybackStatus.PLAYING:
            if self.prev_playback_status != PlaybackStatus.PLAYING:
                log("Not playing -> playing, saving last status...")
                self.last_status, self.last_emoji = await self.mc.get_status_and_emoji()
                log(f"  Saved: {self.last_emoji} {self.last_status}")

            status = self.parse_status(metadata)
            emoji = self.config["status"].get("emoji")

            log(f"Setting new status: {emoji} {status}")

            await self.mc.set_status(status, emoji)
        else:
            await self.restore_last_status()

    async def restore_last_status(self):
        """Restore the previous status."""
        log(f"Restoring to previous status ({self.last_emoji} {self.last_status})")
        if self.last_status is None:
            await self.mc.delete_status()
        else:
            await self.mc.set_status(self.last_status, self.last_emoji)

    async def on_playback_status_change(
        self, pw: PlayerWatcher, new_status: PlaybackStatus
    ):
        await self.set_status(new_status, await pw.get_metadata())

        self.prev_playback_status = new_status

    async def on_metadata_change(self, pw: PlayerWatcher, metadata: Metadata):
        await self.set_status(await pw.get_playback_status(), metadata)

        if self.prev_playback_status is None:
            self.prev_playback_status = await pw.get_playback_status()


def main():
    """Main program loop."""

    np = NowPlaying()
    asyncio.run(np.main())


if __name__ == "__main__":
    main()
