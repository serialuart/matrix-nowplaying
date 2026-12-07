# matrix_nowplaying

A simple Python script to update a Matrix account's status (MSC4426) with the metadata of the currently playing track, from MPRIS.

**This script only works on Linux**, sorry!!

## Why

This is kind of a personal project, and was partially born out of the need to distract myself as I'd gotten blocked on some other things, and needed to *take things slow*.

More crucially, it was an experiment in doing coding without any LLM guidance again, and reclaiming my attention span. It actually felt quite freeing, and I've learnt a bit about Matrix and DBus along the way ^^

## Usage

* Copy `config.toml.example` to `config.toml`
* Run with `uv run matrix-nowplaying`
