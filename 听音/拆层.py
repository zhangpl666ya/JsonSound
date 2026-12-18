"""把一首歌拆成鼓、贝斯、其他、人声，再把"其他"拆成几种乐器。平时由 听音.py 叫，单独一个环境：
    环境/分轨/.venv/Scripts/python.exe 拆层.py 歌 放哪个文件夹
四层用 Demucs（htdemucs_ft，MIT），"其他"再拆用 环境/分轨/细分（53 种乐器，名字会贴错）。要英伟达显卡，一首一分半上下。
拆完再叫 认层.py（环境/听段，AST 模型）给"其他"拆出来的层另认一次名字：两个模型说法一样就去掉"像"，
AST 认出别的乐器就用它的说法，它认不出（合成器多半这样）就留"像…"。
先写进旁边的临时文件夹，全好了才改名，中途关掉不会留半份。
"""
import json, os, shutil, sys, warnings
from pathlib import Path

def _env_dir():
    override = os.environ.get('JSONSOUND_ENV_DIR')
    if override:
        return Path(override).resolve()
    root = os.environ.get('JSONSOUND_ROOT')
    return (Path(root).resolve() if root else Path(__file__).resolve().parents[1]) / '环境'


os.environ['HF_HUB_OFFLINE'] = '1'
warnings.filterwarnings('ignore')
sys.path.insert(0, str(_env_dir() / '分轨/细分'))
PER = 20                                                                   # 每秒记几次响度，画图用
# 大类 → 53 种里属于它的。每类只取整首最响的那一个，不加起来：几个头会重叠，加起来会把别的乐器的残渣也算进来
KIND = {'钢琴': ['piano', 'keys', 'digital-piano', 'harpsichord'], '合成器': ['synth'],
        '吉他': ['guitar', 'acoustic-guitar', 'electric-guitar', 'ukulele', 'mandolin', 'banjo', 'dobro', 'harp'],
        '弦乐': ['strings', 'bowed_strings', 'violin', 'viola', 'cello'], '铜管': ['brass', 'trumpet', 'trombone', 'french-horn', 'tuba'],
        '木管': ['woodwind', 'flute', 'clarinet', 'oboe', 'saxophone', 'bassoon'], '风琴': ['organ', 'accordion', 'harmonica'],
        '敲击旋律': ['marimba', 'glockenspiel', 'bells', 'wind-chimes']}
KEEP_DB, SAME, MOST, LOUD_SEC = -26, .85, 6, 8      # 一层最响处（九成的时刻都不比它响）要过整首 -26 dB；和已留的一层起落相关过 0.85 算同一个声音；最多留 6 层


def main(song, out):
    import numpy as np, torch, soundfile as sf
    from demucs.apply import apply_model
    from demucs.pretrained import get_model
    import 细分
    if not torch.cuda.is_available():
        sys.exit('要有英伟达显卡才能拆')
    x = 细分.read(song)
    m = get_model('htdemucs_ft').eval()
    w = torch.from_numpy(x)
    mu, sd = w.mean(), w.mean(0).std() + 1e-8
    with torch.no_grad(), torch.autocast('cuda', torch.bfloat16):
        s = apply_model(m, ((w - mu) / sd)[None], device='cuda', shifts=0, split=True, overlap=.25, progress=False)[0].float() * sd + mu
    got = {{'drums': '鼓', 'bass': '贝斯', 'vocals': '人声', 'other': '其他'}[k]: v.numpy() for k, v in zip(m.sources, s)}
    del m, s
    torch.cuda.empty_cache()
    power = lambda v: float((v ** 2).mean()) + 1e-12
    rows = [(k, None, got[k]) for k in ('鼓', '贝斯', '其他', '人声')]
    twins = {}

    # "其他"再拆：每类取最响的头；够响、又不是已留的那层换了个名字，才留
    if power(got['其他']) > power(x) / 1000:
        heads = 细分.split(细分.load(), got['其他'], sorted({细分.NAMES.index(n) for v in KIND.values() for n in v}))
        h = 细分.SR // 2
        env = lambda v: (v[:, :v.shape[1] // h * h].reshape(2, -1, h) ** 2).mean((0, 2)) + 1e-12     # 每半秒多响
        top = np.percentile(env(x), 95)
        cand = sorted(((k, max((heads[细分.NAMES.index(n)] for n in v), key=power)) for k, v in KIND.items()), key=lambda c: -power(c[1]))
        keep, twin = [], {}
        def alike(v, u):                   # 两层起落像不像：只看至少一层在响的时候（离它自己最响处 20 dB 内），比它最响处小 30 dB 以下当没有。
            a, b = 10 * np.log10(env(v)), 10 * np.log10(env(u))         # 不只看响的时候，两层同时没声也算"像"；只响十几秒的独奏更是几乎全是没声（12-07 萨克斯和口琴头 0.75，改后 0.96）
            pa, pb = np.percentile(a, 98), np.percentile(b, 98)
            m = (a > pa - 20) | (b > pb - 20)
            return np.corrcoef(np.maximum(a, pa - 30)[m], np.maximum(b, pb - 30)[m])[0, 1] if m.sum() > 4 else 0.
        for k, v in cand:
            same = next((j for j, u in keep if alike(v, u) > SAME), None)
            if same:                       # 拆的模型给两类吐出同一个声音：它自己也分不清是哪类，记下来，认名字时两类都算它说的
                twin.setdefault(same, []).append(k)
                continue
            e = np.sort(env(v))
            loud = 10 * np.log10(e[-min(len(e), LOUD_SEC * 2)] / top)   # 最响的 8 秒有多响：独奏只响十几秒也要留（12-07 真夜中のドア 的萨克斯就是这样漏的）
            if loud > KEEP_DB and len(keep) < MOST:
                keep.append((k, v))
        at = [i for i, r in enumerate(rows) if r[0] == '其他'][0] + 1
        rows[at:at] = [('像' + k, '其他', v) for k, v in keep]
        twins = {'像' + k: twin.get(k, []) for k, _ in keep}
        del heads
        torch.cuda.empty_cache()

    tmp = Path(f'{out}.{os.getpid()}')
    tmp.mkdir(parents=True)
    n = 细分.SR // PER
    env = [np.sqrt((v[:, :v.shape[1] // n * n].reshape(2, -1, n) ** 2).mean((0, 2))) for _, _, v in rows]
    top = max(float(np.percentile(e, 99.8)) for e in env)
    for i, (k, up, v) in enumerate(rows):
        sf.write(tmp / f'{i}.flac', np.clip(v.T, -1, 1), 细分.SR, subtype='PCM_16')
    (tmp / '层.json').write_text(json.dumps([{'名': k, '属于': up, '文件': f'{i}.flac', '响': np.round(np.minimum(e / top, 1), 3).tolist(), **({'同': twins[k]} if twins.get(k) else {})} for i, ((k, up, _), e) in enumerate(zip(rows, env))], ensure_ascii=False), encoding='utf-8')
    rename(tmp)
    try:
        os.replace(tmp, out)
    except OSError:                                                        # 别的窗口先拆好了
        shutil.rmtree(tmp, ignore_errors=True)
        if not (Path(out) / '层.json').exists():
            raise


def rename(d):
    """叫 认层.py 另认一次名字，改 层.json 里的"名"，原来的说法留在"拆的说"。认不了照旧"""
    import subprocess
    py = Path(os.environ['JSONSOUND_SECTION_PYTHON']).resolve() if os.environ.get('JSONSOUND_SECTION_PYTHON') else (_env_dir() / '听段/.venv/Scripts/python.exe')
    try:
        r = subprocess.run([py, Path(__file__).with_name('认层.py'), d], capture_output=True, encoding='utf-8', errors='replace', timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        said = json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return
    f = Path(d) / '层.json'
    L = json.loads(f.read_text(encoding='utf-8'))
    used = set()
    for x in L:
        if x['属于'] and x['文件'] in said:
            k, y = x['名'][1:], said[x['文件']]
            top = next(iter(y['分']), k)
            # 两个模型说法一样（或 AST 说的是拆的模型自己分不清的那类）：不带"像"。
            # 说法不一样：两个都写，"像铜管或风琴"，拆的说法在前。12-07 真夜中のドア：拆的说铜管、AST 说风琴，查资料是铜管；
            # 同一首里拆的说弦乐（弦乐吉他两个头吐同一个声音）、AST 说吉他，是吉他。谁对没有定准，所以都写。
            # 拆的说合成器时不跟着改：AST 本来就认不出合成器
            said_k = [k, *x.get('同', [])]
            a = y['认'] or (top if y['分'].get(top, 0) >= .1 and y['分'][top] >= 3 * y['分'].get(k, 0) else None)
            name = (a if y['认'] else '像' + a) if a in said_k else '像' + k if not a or k == '合成器' else f'像{k}或{a}'
            while name in used:
                name += '2'
            x.update({'名': name, '拆的说': k, '认层': y['分']})
        used.add(x['名'])
    f.write_text(json.dumps(L, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1], sys.argv[2])
