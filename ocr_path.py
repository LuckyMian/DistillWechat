import re


def drive_text(text):
    return text.strip('"“”').replace('：', ':')


def is_drive_line(text):
    return bool(re.fullmatch(r'[A-Za-z]:\S{5,}', drive_text(text)))


def repairs_path(candidate, previous):
    """Allow missing separators and a misread slash between Chinese characters."""
    path, old = map(drive_text, (candidate, previous))
    if not is_drive_line(path) or path[2] != '\\' or '\\' not in path[3:]:
        return False
    if old[2:3] == '\\' and '\\' in old[3:]:
        return False
    old = re.sub(r'(?<=[一-鿿])V(?=[一-鿿])', r'\\', old)
    # Check that only separators disappeared, without regex backtracking.
    old = old.replace('/', '\\')
    pos = 0
    for char in path:
        if old.startswith(char, pos):
            pos += 1
        elif char not in '\\_':
            return False
    return pos == len(old)
