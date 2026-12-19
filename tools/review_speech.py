"""Independent CPU decoding on reviewed phrase boundaries, preserving raw ASR."""
import argparse

from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from studio import MODEL, Path, read, save, stage


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job",type=Path)
    cli.add_argument("boundaries",nargs="+",type=float,help="Internal boundaries in source seconds")
    args=cli.parse_args()
    review_phrases(args.job,args.boundaries)


def review_phrases(job,boundaries,language='hi',audio=None):
    source=read(job/"source.json")
    with stage(job,"faster_whisper.review_phrases",[source["path"],boundaries],
               ["review-words.json","review-segments.json"]):
        model=WhisperModel(str(MODEL),device="cpu",compute_type="int8",cpu_threads=4,local_files_only=True)
        signal=decode_audio(str(audio or source["path"]))
        stops=[0,*boundaries,len(signal)/16000]
        if stops!=sorted(set(stops)):
            raise ValueError("Boundaries must increase within source duration")
        words=[]
        report=[]
        for a,b in zip(stops,stops[1:]):
            segments,_=model.transcribe(signal[round(a*16000):round(b*16000)],language=language,
                beam_size=5,word_timestamps=True,condition_on_previous_text=False,vad_filter=False)
            for seg in segments:
                report.append(dict(start=a+seg.start,end=a+seg.end,text=seg.text))
                for w in seg.words or []:
                    words.append(dict(id=len(words),start=round(a+w.start,3),end=round(a+w.end,3),
                            word=w.word,probability=round(float(w.probability),3),
                            uncertain=bool(w.probability<0.65)))
        save(job/"review-words.json",words)
        save(job/"review-segments.json",report)
    return report,words


if __name__=="__main__":
    main()



