"""Download the Demucs separation model only when the user explicitly asks."""

from importlib.util import find_spec


def main() -> None:
    if find_spec("demucs") is None or find_spec("torch") is None:
        raise SystemExit("Install Instrument analysis in Settings before downloading its separation model.")
    from demucs.pretrained import get_model

    print("Downloading the instrument separation model; no songs are uploaded …", flush=True)
    get_model("htdemucs")
    print("Instrument separation model is ready for offline preparation.", flush=True)


if __name__ == "__main__":
    main()
