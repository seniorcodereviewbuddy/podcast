# Podcast

This is a personal program I've developed over several years to handle my podcast routine/approach.
This program is responsible for managing the podcast files on my computer, and when requested to, copying
them over to my android device.

There isn't any overarching design or plan, the program has just adjusted over time based on my needs.

It is very unlikely that anyone would find this program applicable to them, but since I've often referred
to this repo on my YouTube channel (https://www.youtube.com/@SeniorCodeReviewBuddy) I figured that I should
open source it so people can take a look if they like.

## Setup

### Prerequisites

- [mise](https://mise.jdx.dev/) — manages Python and uv versions
- [ADB](https://developer.android.com/tools/adb) installed and on PATH

FFmpeg does not need to be installed separately: the `static-ffmpeg` Python package downloads it the first time
the program or the tests run.

### Install

```bash
# Install Python and uv via mise
mise install

# Install Python dependencies
uv sync

# Install the git pre-commit hook
uv run pre-commit install
```

### Run

```bash
# Run all tests
uv run python run_tests.py

# Run main script
uv run python prepare_for_phone.py
```
