"""听歌词：每句唱了什么、从第几秒到第几秒，打印一行 JSON。平时由 听音.py 叫，和 听段.py 用同一个环境：
    环境/听段/.venv/Scripts/python.exe 听词.py 歌
模型是 Whisper large-v3-turbo（MIT，faster-whisper 版，在 D:/AI/cache/huggingface）。整首原曲直接听，和先拆出人声差不多准。
时间只准到半秒上下（句头常比真正开口早），够知道这句落在哪一小节，不够卡拍子。同音字会错，读意思够用。
"""
import json, re, os, sys, warnings
os.environ['HF_HUB_OFFLINE'] = '1'
warnings.filterwarnings('ignore')
MODEL = 'mobiuslabsgmbh/faster-whisper-large-v3-turbo'


def main(song):
    import torch   # 先载 torch：faster-whisper 要借它带的 cublas、cudnn
    from faster_whisper import WhisperModel
    if not torch.cuda.is_available():
        sys.exit('要有英伟达显卡才能听歌词')
    m = WhisperModel(MODEL, device='cuda', compute_type='float16')
    # 不用 VAD（它是为说话训练的，歌里会切掉人声）；不接上一句（不然一句听错，后面跟着错一串）
    seg, info = m.transcribe(song, word_timestamps=True, vad_filter=False, condition_on_previous_text=False, beam_size=5)
    lines = []
    for s in seg:
        t = s.text.strip()
        sure = sum(w.probability for w in s.words) / max(1, len(s.words))
        # 没人唱时它会编出 "Thank you""Thanks for watching" 这类字幕腔：整句把握 < -0.85，或偏低且每个字也没把握。
        # 三首真歌的真歌词整句最低 -0.79、字 0.8 以上；纯音乐里编的整句 -0.75～-3.1、字 0.64 以下
        # 日文歌开头没唱词时还会编片头字幕："作詞・作曲・編曲 …"（12-07 真夜中のドア，把伴唱的哼声听成这句）
        if re.search(r'作詞|作曲|編曲|字幕|ご視聴|チャンネル登録|作词|编曲|字幕组|Subtitles by|Thanks for watching', t, re.I):
            continue
        if not t or s.avg_logprob < -.85 or (s.avg_logprob < -.6 and sure < .7) or s.compression_ratio > 2.6:
            continue
        lines.append([round(s.start, 2), round(s.end, 2), t])
    print(json.dumps({'语言': info.language, '把握': round(info.language_probability, 2), '句': lines}, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1])
