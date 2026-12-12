"""给"其他"拆出来的每层再认一次名字。拆层.py 拆完自动叫，单独一个环境：
    环境/听段/.venv/Scripts/python.exe 认层.py 拆好的文件夹
拆的模型（53 种乐器）按"像哪种乐器"把声音分开，但名字常贴错；这里换一个只认声音、不拆的模型
（AST，在 AudioSet 527 类声音上训的，BSD-3，346 MB）听每一层响的那几段，两个说法对一对。
打一行 JSON：{层的文件: {"认": 大类或 null, "分": {大类: 分}}}。认不了就什么也不打，拆层照旧。
"""
import json, os, sys, warnings
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
warnings.filterwarnings('ignore')
M = 'MIT/ast-finetuned-audioset-10-10-0.4593'
# AudioSet 里的类 → 我们的大类。合成器能学任何乐器，这个模型基本认不出它，认不出就只说"认不出"
FAM = {'钢琴': ['Piano', 'Electric piano', 'Keyboard (musical)', 'Harpsichord'],
       '合成器': ['Synthesizer', 'Sampler'],
       '吉他': ['Guitar', 'Electric guitar', 'Acoustic guitar', 'Steel guitar, slide guitar', 'Strum', 'Plucked string instrument', 'Banjo', 'Sitar', 'Mandolin', 'Zither', 'Harp'],
       '弦乐': ['Bowed string instrument', 'String section', 'Violin, fiddle', 'Cello', 'Pizzicato', 'Double bass', 'Orchestra'],
       '铜管': ['Brass instrument', 'French horn', 'Trumpet', 'Trombone'],
       '木管': ['Wind instrument, woodwind instrument', 'Flute', 'Saxophone', 'Clarinet', 'Bagpipes'],
       '风琴': ['Organ', 'Electronic organ', 'Hammond organ', 'Accordion', 'Harmonica'],
       '敲击旋律': ['Mallet percussion', 'Marimba, xylophone', 'Glockenspiel', 'Vibraphone', 'Steelpan', 'Tubular bells', 'Chime', 'Wind chime']}
WIN, SURE = 10.24, .2           # 一次听 10.24 秒（它受训的长度）；大类分到 0.2 、又是第二名的两倍以上才算认出来


def main(d):
    import numpy as np, soundfile as sf, torch, torchaudio
    from transformers import ASTFeatureExtractor, ASTForAudioClassification
    fe = ASTFeatureExtractor.from_pretrained(M)
    m = ASTForAudioClassification.from_pretrained(M).eval()
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    m = m.to(dev).half() if dev == 'cuda' else m
    idx = {v: int(k) for k, v in m.config.id2label.items()}
    out = {}
    for x in json.loads((Path(d) / '层.json').read_text(encoding='utf-8')):
        if not x['属于']:
            continue
        y, sr = sf.read(Path(d) / x['文件'], dtype='float32')
        y = torchaudio.functional.resample(torch.from_numpy(y.mean(1)), sr, 16000).numpy()
        env = np.array(x['响'])                                           # 每秒 20 个
        W = int(WIN * 16000)
        # 只听这层够响的地方：按响度挑最响的几窗（最多 12 窗），不让安静处的残渣拉低分数
        starts = list(range(0, max(1, len(y) - W + 1), W // 2))
        score = [env[int(s / 16000 * 20):int((s + W) / 16000 * 20)].mean() if len(env) else 0 for s in starts]
        pick = [s for _, s in sorted(zip(score, starts), reverse=True)[:12] if _ > .1 * max(score)]
        if not pick:
            continue
        P = []
        for i in range(0, len(pick), 6):
            v = fe([y[s:s + W] for s in pick[i:i + 6]], sampling_rate=16000, return_tensors='pt')['input_values'].to(dev)
            with torch.no_grad():
                P.append(torch.sigmoid(m(v.half() if dev == 'cuda' else v).logits).float().cpu().numpy())
        p = np.percentile(np.concatenate(P), 75, axis=0)                   # 响的几窗里偏上的那个：乐器常只在一部分窗里独当一面
        fam = {k: float(max(p[idx[c]] for c in cs)) for k, cs in FAM.items()}
        best = max(fam, key=fam.get)
        out[x['文件']] = {'认': best if fam[best] >= SURE and fam[best] >= 2 * sorted(fam.values())[-2] else None, '分': {k: round(v, 2) for k, v in sorted(fam.items(), key=lambda kv: -kv[1])[:3]}}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1])
