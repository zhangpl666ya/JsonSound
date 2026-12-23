# -*- coding: utf-8 -*-
"""人留的话不能丢。AI 常常先读谱、想半天、再拿那份旧的整份写回来，中间人刚留的话就没了。
所以另存一份底子（出/留言.<谱名>.json）：谱里少了哪条，又没人说过要删，就放回去。
说过要删：命令行 留言 --删，或窗口里点 ×。只用标准库。
"""
import json, os
from pathlib import Path

import 命令, 查谱


def key(n):
    """同一条话：AI 在上面加了别的字段也还认得"""
    return json.dumps([n.get(k) for k in ('在', '到', '层', '话', '时')], ensure_ascii=False) if isinstance(n, dict) else json.dumps(n, ensure_ascii=False)


def _box(score, d=None):
    d = d if d is not None else (查谱.read(score)[0] or {})
    return Path(score).parent / str(d.get('出') or '出') / f'留言.{Path(score).stem}.json'


def hold(score):
    """读改写留言的时候占住，窗口和命令行不会互相盖"""
    box = _box(score); box.parent.mkdir(exist_ok=True)
    return 命令.locked(box.with_name('.留言锁'))


def write(score, d):
    score = Path(score); tmp = score.with_name(f'{score.name}.{os.getpid()}.tmp')
    try:
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8'); 命令.swap(tmp, score)
    except BaseException:
        tmp.unlink(missing_ok=True); raise


def sync(score, gone=()):
    """对一遍底子，返回放回去几条。要先 hold。gone：这次说好要删的。谱正写坏着就不动"""
    d, bad = 查谱.read(score)
    if bad:
        return 0
    box = _box(score, d)
    try:
        kept = json.loads(box.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        kept = []
    now = d.get('留言') if isinstance(d.get('留言'), list) else []
    have, gone = set(map(key, now)), set(map(key, gone))
    lost = [n for n in kept if key(n) not in have and key(n) not in gone]
    if lost:
        d['留言'] = now = now + lost
        write(score, d)
    if now != kept:
        tmp = box.with_name(f'{box.name}.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(now, ensure_ascii=False), encoding='utf-8'); 命令.swap(tmp, box)
    return len(lost)


def forget(score):
    """这个位置换成一首新的：旧底子不要了"""
    命令.drop(_box(score))
