import logging
from functools import reduce
import cv2
import numpy as np
import struct
import math
from time import time
import os.path
from common import SushiError, clip

WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_EXTENSIBLE = 0xFFFE


class _RiffChunk(object):
    """Minimal little-endian RIFF chunk reader (replaces deprecated stdlib chunk)."""

    def __init__(self, file):
        self.file = file
        header = file.read(8)
        if len(header) < 8:
            raise EOFError
        self.chunkname, self.chunksize = struct.unpack('<4sI', header)
        self.size_read = 0

    def getname(self):
        return self.chunkname

    def read(self, size=-1):
        if size < 0 or size > self.chunksize - self.size_read:
            size = self.chunksize - self.size_read
        if size <= 0:
            return b''
        data = self.file.read(size)
        self.size_read += len(data)
        return data

    def skip(self):
        remaining = self.chunksize - self.size_read
        if self.chunksize & 1:
            remaining += 1
        if remaining > 0:
            self.file.seek(remaining, 1)
            self.size_read = self.chunksize


class DownmixedWavFile(object):
    _file = None

    def __init__(self, path):
        super(DownmixedWavFile, self).__init__()
        self._file = open(path, 'rb')
        try:
            riff = _RiffChunk(self._file)
            if riff.getname() != b'RIFF':
                raise SushiError('File does not start with RIFF id')
            if riff.read(4) != b'WAVE':
                raise SushiError('Not a WAVE file')

            fmt_chunk_read = False
            data_chunk_read = False
            file_size = os.path.getsize(path)

            while True:
                try:
                    chunk = _RiffChunk(self._file)
                except EOFError:
                    break

                if chunk.getname() == b'fmt ':
                    self._read_fmt_chunk(chunk)
                    fmt_chunk_read = True
                elif chunk.getname() == b'data':
                    if not fmt_chunk_read:
                        raise SushiError('WAV data chunk appeared before fmt chunk')
                    if file_size > 0xFFFFFFFF:
                        # large broken wav
                        self.frames_count = (file_size - self._file.tell()) // self.frame_size
                    else:
                        self.frames_count = chunk.chunksize // self.frame_size
                    data_chunk_read = True
                    break
                chunk.skip()
            if not fmt_chunk_read or not data_chunk_read:
                raise SushiError('Invalid WAV file')
        except Exception:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def __del__(self):
        self.close()

    def close(self):
        if self._file:
            self._file.close()
            self._file = None

    def readframes(self, count):
        if not count:
            return np.empty(0, dtype=np.float32)
        data = self._file.read(count * self.frame_size)
        if not data:
            return np.empty(0, dtype=np.float32)
        usable = (len(data) // self.frame_size) * self.frame_size
        if usable == 0:
            return np.empty(0, dtype=np.float32)
        if usable != len(data):
            data = data[:usable]
        if self.sample_width == 2:
            unpacked = np.frombuffer(data, dtype=np.int16)
        elif self.sample_width == 3:
            raw_bytes = np.frombuffer(data, dtype=np.int8)
            unpacked = np.zeros(len(data) // 3, np.int16)
            unpacked.view(dtype='int8')[0::2] = raw_bytes[1::3]
            unpacked.view(dtype='int8')[1::2] = raw_bytes[2::3]
        else:
            raise SushiError('Unsupported sample width: {0}'.format(self.sample_width))

        unpacked = unpacked.astype('float32')

        if self.channels_count == 1:
            return unpacked
        else:
            min_length = len(unpacked) // self.channels_count
            real_length = len(unpacked) / float(self.channels_count)
            if min_length != real_length:
                logging.error("Length of audio channels didn't match. This might result in broken output")

            channels = (unpacked[i::self.channels_count] for i in range(self.channels_count))
            data = reduce(lambda a, b: a[:min_length]+b[:min_length], channels)
            data /= float(self.channels_count)
            return data

    def _read_fmt_chunk(self, chunk):
        header = chunk.read(14)
        if len(header) < 14:
            raise SushiError('Truncated WAV fmt chunk')
        wFormatTag, self.channels_count, self.framerate, dwAvgBytesPerSec, wBlockAlign = struct.unpack('<HHLLH',
                                                                                                       header)
        if wFormatTag == WAVE_FORMAT_PCM or wFormatTag == WAVE_FORMAT_EXTENSIBLE:  # ignore the rest
            bps_raw = chunk.read(2)
            if len(bps_raw) < 2:
                raise SushiError('Truncated WAV fmt chunk (missing bits per sample)')
            bits_per_sample = struct.unpack('<H', bps_raw)[0]
            self.sample_width = (bits_per_sample + 7) // 8
        else:
            raise SushiError('unknown format: {0}'.format(wFormatTag))
        if self.channels_count <= 0 or self.framerate <= 0 or self.sample_width <= 0:
            raise SushiError('Invalid WAV format parameters: channels={0}, rate={1}, width={2}'
                             .format(self.channels_count, self.framerate, self.sample_width))
        self.frame_size = self.channels_count * self.sample_width


class WavStream(object):
    READ_CHUNK_SIZE = 1  # one second, seems to be the fastest
    PADDING_SECONDS = 10

    def __init__(self, path, sample_rate=12000, sample_type='uint8'):
        if sample_type not in ('float32', 'uint8'):
            raise SushiError('Unknown sample type of WAV stream, must be uint8 or float32')
        if sample_rate <= 0:
            raise SushiError('Sample rate must be positive, got {0}'.format(sample_rate))

        stream = DownmixedWavFile(path)
        before_read = time()
        try:
            if stream.frames_count <= 0:
                raise SushiError('WAV file contains no audio frames: {0}'.format(path))
            total_seconds = stream.frames_count / float(stream.framerate)
            downsample_rate = sample_rate / float(stream.framerate)

            self.sample_count = math.ceil(total_seconds * sample_rate)
            self.sample_rate = sample_rate
            # pre-allocating zeroed data array and room for padding
            self.padding_size = int(self.PADDING_SECONDS * sample_rate)
            self.data = np.zeros((1, int(self.padding_size * 2 + self.sample_count)), np.float32)

            seconds_read = 0
            samples_read = self.padding_size
            while seconds_read < total_seconds:
                data = stream.readframes(int(self.READ_CHUNK_SIZE * stream.framerate))
                if len(data) == 0:
                    break
                new_length = int(round(len(data) * downsample_rate))
                remaining = self.padding_size + self.sample_count - samples_read
                if new_length > remaining:
                    new_length = remaining
                if new_length <= 0:
                    break

                dst_view = self.data[0][samples_read:samples_read+new_length]

                if downsample_rate != 1 or len(data) != new_length:
                    data = data.reshape((1, len(data)))
                    data = cv2.resize(data, (new_length, 1), interpolation=cv2.INTER_NEAREST)[0]

                np.copyto(dst_view, data, casting='no')
                samples_read += new_length
                seconds_read += self.READ_CHUNK_SIZE

            actual_samples = samples_read - self.padding_size
            if actual_samples <= 0:
                raise SushiError('WAV file contains no readable audio samples: {0}'.format(path))
            if actual_samples < self.sample_count:
                self.sample_count = actual_samples
                self.data = self.data[:, :self.padding_size * 2 + self.sample_count]

            # padding the audio from both sides using actual first/last samples
            self.data[0][0:self.padding_size].fill(self.data[0][self.padding_size])
            self.data[0][samples_read:].fill(self.data[0][samples_read - 1])

            # normalizing
            # also clipping the stream by 3*median value from both sides of zero
            pos_vals = self.data[self.data >= 0]
            neg_vals = self.data[self.data <= 0]
            max_value = float(np.median(pos_vals, overwrite_input=True)) * 3 if pos_vals.size else 1.0
            min_value = float(np.median(neg_vals, overwrite_input=True)) * 3 if neg_vals.size else -1.0

            np.clip(self.data, min_value, max_value, out=self.data)

            self.data -= min_value
            span = max_value - min_value
            if span != 0:
                self.data /= span

            if sample_type == 'uint8':
                self.data *= 255.0
                self.data += 0.5
                self.data = self.data.astype('uint8')

        except SushiError:
            raise
        except Exception as e:
            raise SushiError('Error while loading {0}: {1}'.format(path, e))
        finally:
            stream.close()
        logging.info('Done reading WAV {0} in {1}s'.format(path, time() - before_read))

    @property
    def duration_seconds(self):
        return self.sample_count / float(self.sample_rate)

    def get_substream(self, start, end):
        total_len = self.data.shape[1]
        start_off = int(clip(self._get_sample_for_time(start), 0, total_len))
        end_off = int(clip(self._get_sample_for_time(end), start_off, total_len))
        return self.data[:, start_off:end_off]

    def _get_sample_for_time(self, timestamp):
        # this function gets REAL sample for time, taking padding into account
        return int(self.sample_rate * timestamp) + self.padding_size

    def find_substream(self, pattern, window_center, window_size):
        if pattern.ndim != 2 or pattern.shape[1] == 0:
            return 1.0, None
        start_time = clip(window_center - window_size, -self.PADDING_SECONDS, self.duration_seconds)
        end_time = clip(window_center + window_size, 0, self.duration_seconds + self.PADDING_SECONDS)

        total_len = self.data.shape[1]
        start_sample = int(clip(self._get_sample_for_time(start_time), 0, total_len))
        end_sample = int(clip(self._get_sample_for_time(end_time) + len(pattern[0]), start_sample, total_len))

        search_source = self.data[:, start_sample:end_sample]
        if search_source.shape[1] < pattern.shape[1]:
            return 1.0, None
        result = cv2.matchTemplate(search_source, pattern, cv2.TM_SQDIFF_NORMED)
        min_idx = int(result.argmin(axis=1)[0])
        diff = float(result[0][min_idx])
        if not math.isfinite(diff):
            return 1.0, None

        return diff, start_time + (min_idx / float(self.sample_rate))
