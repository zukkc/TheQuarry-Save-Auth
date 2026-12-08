# The Quarry Save Auth

A lightweight Python utility for verifying and regenerating the MD5 digest of The Quarry (2022) PC save files after save editing or checkpoint rollback.

Requires Python 3.10+. No external dependencies.

This tool only repairs the save digest; it does not edit save contents or perform checkpoint rollback.

## Usage

Verify a save without modifying it:

```sh
python3 fix_the_quarry_save_auth.py --verify SaveGame0.sav
```

Regenerate the digest:

```sh
python3 fix_the_quarry_save_auth.py SaveGame0.sav
```

Creates `SaveGame0_auth_fixed.sav` without modifying the original.

Optionally specify an output path:

```sh
python3 fix_the_quarry_save_auth.py SaveGame0.sav repaired.sav
```

## Algorithm

The save digest is calculated from the entire file, excluding the final 32 bytes, by removing NUL bytes, replacing non-ASCII bytes with `?`, and computing MD5.

```python
import hashlib

def quarry_auth(body: bytes) -> str:
    transformed = bytes(
        (b if b < 0x80 else 0x3F)
        for b in body if b != 0
    )
    return hashlib.md5(transformed).hexdigest()
```

Only the trailing digest is replaced. The save body remains unchanged.

Originally reverse-engineered in August 2026 during checkpoint rollback experiments.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

- 36/36 automated tests passed.
- 3/3 PC saves from 2022 matched their original MD5 digests ([Speedrun.com](https://www.speedrun.com/the_quarry/resources)).

Loading modified saves in-game has not been retested.

## Related project

[QuarrySaveManager](https://github.com/coreynguyen/QuarrySaveManager) — save editing and format documentation.

## License

[MIT](LICENSE)
