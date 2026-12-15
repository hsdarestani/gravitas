"""Update only the Pulsar flags in the existing production service environment."""

import os
from pathlib import Path
import sys
import tempfile


ENV_FILE = Path('/etc/gravitas/backend.env')
SETTINGS = {
    'pilot': ('1', '0', '1'),
    'public': ('1', '1', '1'),
    'off': ('0', '0', '0'),
}
FLAGS = ('GQ_PULSAR_V11_PILOT', 'GQ_PULSAR_V11_PUBLIC', 'GQ_PULSAR_CAPTURE_CONTENT')


def set_mode(path, mode):
    metadata = path.stat()
    original = path.read_text()
    if mode == 'public' and 'GQ_PULSAR_V11_PILOT=1' not in original.splitlines():
        raise ValueError('Public activation requires an enabled Core pilot.')
    retained = [line for line in original.splitlines() if line.partition('=')[0] not in FLAGS]
    settings = [f'{key}={value}' for key, value in zip(FLAGS, SETTINGS[mode], strict=True)]
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write('\n'.join([*retained, *settings]) + '\n')
            file.flush()
            os.fsync(file.fileno())
            os.fchown(file.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(file.fileno(), metadata.st_mode & 0o777)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    print(f'Pulsar V1.1 mode set to {mode}.')


if __name__ == '__main__':
    set_mode(ENV_FILE, sys.argv[1])
