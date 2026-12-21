"""Private installation settings shared by all three entry points."""

import json
import os
import pathlib
import re

import user_context


def absolute(value):
    path = pathlib.Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Expected an absolute installation path')
    return path


def required(data, key):
    value = data[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(key)
    return value


def component(data, key):
    value = required(data, key)
    if not re.fullmatch(r'[\w.-]+', value) or value in {'.', '..'}:
        raise ValueError(key)
    return value


def positive(data, key):
    value = data[key]
    if type(value) is not int or value <= 0:
        raise ValueError(key)
    return value


CONFIG = json.loads(absolute(os.environ['ASPECT_QUEUE_CONFIG']).read_text())
if CONFIG.get('runtime_user') is not None:
    user = CONFIG['runtime_user']
    user_context.validate(user['uid'], user['home'], CONFIG['aspect'])
T = absolute(CONFIG['scratch'])
R = T / 'aspect-queue-runner'
PY = str(absolute(CONFIG['python']))
RUNNER = str(pathlib.Path(__file__).resolve().with_name('runner.py'))
