# Sushi Python 2→3 Compatibility Fixes

Full list of fixes needed to run sushi on Python 3.13+ with numpy 2.x.

## wav.py

### 1. `from chunk import Chunk` → custom Chunk class

Python 3.12+ removed the `chunk` module (PEP 594). Replace with a minimal Chunk implementation:

```python
import struct
from functools import reduce

class Chunk:
    """Minimal replacement for the removed `chunk` module (PEP 594, Python 3.12+)."""
    def __init__(self, file, bigendian=False):
        self.file = file
        self.bigendian = bigendian
        header = file.read(8)
        if len(header) < 8:
            raise EOFError
        self.name = header[:4].decode('ascii', errors='replace')
        self.chunksize = struct.unpack('>I' if bigendian else '<I', header[4:8])[0]
        self.size_read = 0
        self._pad = self.chunksize & 1  # RIFF word-alignment

    def getname(self):
        return self.name

    def read(self, size=-1):
        if size < 0:
            size = self.chunksize - self.size_read
        else:
            size = min(size, self.chunksize - self.size_read)
        data = self.file.read(size)
        self.size_read += len(data)
        return data

    def skip(self):
        remaining = self.chunksize - self.size_read
        if remaining > 0:
            self.file.seek(remaining, 1)
        if self._pad:
            self.file.seek(1, 1)
```

### 2. Add `from functools import reduce`

Add to imports at top of wav.py.

### 3. `np.fromstring(data, dtype=np.int16)` → `np.frombuffer(data, dtype=np.int16)`

numpy 2.x removed `np.fromstring`.

### 4. `len(data) / 3` → `len(data) // 3`

Python 3 `/` returns float, which breaks numpy array sizing. Use `//` for integer.

## sushi.py

### 5. `e.message` → `str(e)`

Python 3 exceptions don't have `.message`. Replace all occurrences with `str(e)`.

### 6. `np.split(tv_audio, [len(tv_audio[0])//2], axis=1)` → use `int()`

numpy 2.x rejects numpy integer types as split indices:

```python
# BEFORE (breaks on numpy 2.x):
left_audio_half, right_audio_half = np.split(tv_audio, [len(tv_audio[0])//2], axis=1)

# AFTER:
split_idx = int(len(tv_audio[0])//2)
left_audio_half, right_audio_half = np.split(tv_audio, [split_idx], axis=1)
```

## subs.py

### 7. Raw string prefixes on regex patterns

Add `r` prefix to all regex strings to avoid `SyntaxWarning: invalid escape sequence`.

```python
# BEFORE:
EVENT_REGEX = re.compile("""...""", flags=re.VERBOSE | re.DOTALL)

# AFTER:
EVENT_REGEX = re.compile(r"""...""", flags=re.VERBOSE | re.DOTALL)
```

### 8. `e.message` → `str(e)` (same as sushi.py)

## General py2→py3 changes (already done in this project's sushi_src)

- `izip` → `zip`
- `xrange` → `range`
- `unicode` → `str`
- `.iteritems()` → `.items()`
- `print` statements → `print()` function calls

## tests/subtitles.py

### 9. `\N` in string literals → escape as `\\N`

Python 3.12+ rejects `\N` in non-raw strings as an invalid unicode escape. The original sushi test file contains ASS subtitle text with `\N` (ASS newline marker) inside Python string literals:

```python
# BEFORE (SyntaxError on py3.12+):
self.assertEquals("Are you trying to (ouch) crush it (ouch)\N like a (ouch) vise (ouch, ouch)?", event.text)

# AFTER:
self.assertEquals("Are you trying to (ouch) crush it (ouch)\\N like a (ouch) vise (ouch, ouch)?", event.text)
```

This only affects `tests/subtitles.py`, not the main sushi source files.

## Verification

After applying all fixes, test imports:

```python
import sys; sys.path.insert(0, '.')
import wav, subs, sushi
print('All imports OK')
```

Then test a single episode end-to-end with a known-good WAV pair.

Verify all .py files parse cleanly:
```bash
find . -name '*.py' -not -path './.git/*' | while read f; do
    python3 -c "import ast; ast.parse(open('$f').read())" 2>&1 && echo "OK: $f" || echo "FAIL: $f"
done
```
