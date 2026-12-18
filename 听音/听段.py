"""认段落（前奏、主歌、副歌……）和风格，打印一行 JSON。平时由 听音.py 叫，单独一个环境：
    环境/听段/.venv/Scripts/python.exe 听段.py 歌
段落用 SongFormer，风格和情绪用 MuQ-MuLan（只许非商用）。8 GB 显存够用，一首歌一分钟上下。
"""
import json, os, shutil, subprocess, sys, warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _repo_root():
    env_root = os.environ.get('JSONSOUND_ROOT')
    return Path(env_root).resolve() if env_root else HERE.parent


def _env_dir():
    override = os.environ.get('JSONSOUND_ENV_DIR')
    return Path(override).resolve() if override else (_repo_root() / '环境')


def _is_commercial_safe():
    val = os.environ.get('JSONSOUND_COMMERCIAL_SAFE')
    if val is not None and val.strip() != '':
        norm = val.strip().lower()
        if norm in ('1', 'true', 'yes', 'on'):
            return True
        if norm in ('0', 'false', 'no', 'off'):
            return False
    cfg_override = os.environ.get('JSONSOUND_CONFIG')
    cfg_path = Path(cfg_override).resolve() if cfg_override else (_repo_root() / 'config.json')
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
            if isinstance(cfg, dict) and 'commercial_safe' in cfg:
                return bool(cfg['commercial_safe'])
        except (OSError, ValueError):
            pass
    return False


def _resolve_ffmpeg():
    for key in ('JSONSOUND_FFMPEG', 'FFMPEG_PATH'):
        val = os.environ.get(key)
        if val:
            return str(Path(val).resolve()) if os.path.sep in val or '/' in val else val
    bundled = _env_dir() / 'ffmpeg/ffmpeg.exe'
    if bundled.is_file():
        return str(bundled)
    return shutil.which('ffmpeg') or str(bundled)


H = _env_dir() / '听段'
os.environ.update(HF_HUB_OFFLINE='1', SONGFORMER_LOCAL_DIR=str(H / 'SongFormer'))
sys.path.append(str(H / 'SongFormer'))
warnings.filterwarnings('ignore')
NAMES = {'intro': '前奏', 'verse': '主歌', 'pre-chorus': '铺垫', 'prechorus': '铺垫', 'chorus': '副歌', 'bridge': '桥段', 'inst': '间奏', 'outro': '尾奏', 'silence': '没声音'}


def main(song):
    if _is_commercial_safe():
        print(json.dumps({
            '跳过': True,
            '商业安全': True,
            '原因': 'commercial_safe 模式已启用：已跳过非商用段落与风格情绪模型（SongFormer / MuQ-MuLan）',
            '段': [],
            '风格': [],
        }, ensure_ascii=False))
        return
    import numpy as np, torch
    from omegaconf import OmegaConf
    from safetensors import safe_open
    from safetensors.torch import load_file
    from muq import MuQ
    from muq.muq_mulan.models.audio import AudioSpectrogramTransformerPretrained
    from configuration_songformer import SongFormerConfig
    from modeling_songformer import SongFormerModel
    if not torch.cuda.is_available():
        sys.exit('要有英伟达显卡才能认段落')
    ff = _resolve_ffmpeg()
    y = np.frombuffer(subprocess.run([ff, '-v', 'error', '-nostdin', '-i', song, '-vn', '-af', 'aresample=24000:async=1:first_pts=0', '-ac', '1', '-f', 'f32le', '-'], capture_output=True, check=True).stdout, np.float32).copy()
    half = lambda: torch.autocast('cuda', torch.bfloat16)

    # 大模型跑半精度省显存，最后的小头跑全精度
    m = SongFormerModel(SongFormerConfig()).eval()
    m.load_state_dict(load_file(H / '段.safetensors'), assign=True)
    m.cuda()
    head = m.songformer.infer

    def full(**k):
        k['input_embeddings'] = k['input_embeddings'].float()
        with torch.autocast('cuda', enabled=False):
            return head(**k)
    m.songformer.infer = full
    with half():
        parts = [{'名': NAMES.get(s['label'], s['label']), '起': round(float(s['start']), 2), '止': round(float(s['end']), 2)} for s in m(y)]
    del m, head, full
    torch.cuda.empty_cache()

    MuQ.from_pretrained = classmethod(lambda c, *a, **k: MuQ(OmegaConf.load(H / 'SongFormer/muq_config2.json')))   # 只搭空壳，参数在下面装
    with safe_open(H / '风格.safetensors', 'pt') as f:
        names, sd = f.metadata()['名字'].split('、'), {k: f.get_tensor(k) for k in f.keys()}
    ear = AudioSpectrogramTransformerPretrained(model_name='OpenMuQ/MuQ-large-msd-iter', model_dim=1024, use_layer_idx=-1, dim=768, tf_depth=0, heads=8, dim_head=64, ff_mult=4).eval()
    ear.load_state_dict({k[6:]: v for k, v in sd.items() if k.startswith('audio.')}, assign=True)
    ear.cuda()
    n, sr = 240000, 24000
    unit = torch.nn.functional.normalize

    @torch.no_grad()
    def hear(y):   # 一段声音 → 一个方向：切成 10 秒一块，各块的方向取平均
        clips = [np.resize(y[i:i + n], n) for i in range(0, len(y), n) if len(y) - i > n / 2 or not i]
        with half():
            v = torch.cat([unit(torch.nn.functional.linear(ear(torch.tensor(c)[None].cuda()).float(), sd['proj.weight'].cuda(), sd['proj.bias'].cuda()).float(), dim=-1) for c in clips])
        return unit(v.mean(0), dim=-1).float()
    whole = hear(y)
    like = (whole @ sd['文字'].cuda().float().T).tolist()

    # 情绪：同一个方向和情绪词比。数只能比大小：整首和别的歌比，各段和本曲别段比
    with safe_open(H / '情绪.safetensors', 'pt') as f:
        moods, T = f.metadata()['名字'].split('、'), f.get_tensor('文字').cuda().float()
    top = (whole @ T.T).tolist()
    rows = [(p, (hear(y[int(p['起'] * sr):int(p['止'] * sr)]) @ T.T).cpu().numpy()) for p in parts if p['止'] - p['起'] >= 4]
    mean = np.mean([r for _, r in rows], 0) if rows else 0
    mood = {'整首': [[a, round(x, 3)] for x, a in sorted(zip(top, moods), reverse=True)],
            '段': [{'起': p['起'], '止': p['止'], '名': p['名'], '比别段': {a: round(float(x), 3) for a, x in zip(moods, r - mean)}} for p, r in rows]}
    print(json.dumps({'段': parts, '风格': [[a, round(x, 2)] for x, a in sorted(zip(like, names), reverse=True)], '情绪': mood}, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1])
