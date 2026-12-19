"""Regression checks for delivery configuration, scoped assets and caption timing."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import production as prod

class Delivery(unittest.TestCase):
    def test_identifiers(self):
        for bad in ["../bad","a/b","https://x",""]:
            with self.assertRaises(ValueError):prod.token(bad)

    def test_invalid_revision(self):
        with self.assertRaises(ValueError):prod.revision("../job")

    def test_duplicate_queue_id(self):
        with self.assertRaises(ValueError):prod.batch(dict(name="test",jobs=[{"id":"a"},{"id":"a"}]))

    def test_rendered_caption_changes(self):
        with tempfile.TemporaryDirectory() as path:
            work=Path(path)
            (work/"roman.ass").write_text("[Events]\nDialogue: old",encoding="utf8")
            cues=[dict(start=.3,end=1,words=[10,11],roman="Hello दुनिया")]
            timeline=dict(word_map=[dict(id=10,output=[.3,.64]),dict(id=11,output=[.64,1])])
            args=(work,work,cues,timeline,"roman",["","","words",0,"",60],"#ABCDE0",10,"Nirmala UI")
            self.assertEqual(prod.subtitles(*args),1)
            self.assertIn(r"{\k34}Hello {\k36}दुनिया",(work/"roman.ass").read_text(encoding="utf8"))
            cues[0]["roman"]="Edited phrase text"
            self.assertEqual(prod.subtitles(*args),0)
            cues[0]["roman"]="{override}"
            with self.assertRaises(ValueError):prod.subtitles(*args)

    def test_wrong_scope(self):
        with patch("production.revision",return_value=Path(".")),patch("production.read",return_value={"source_sha256":"x"}):
            with self.assertRaisesRegex(ValueError,"project scope"):prod.finish(dict(revision="unused",project="wrong"))

    def test_job_failure_isolation(self):
        with tempfile.TemporaryDirectory() as path,patch("production.finish",side_effect=[dict(cached=True),ValueError("invalid"),dict(cached=False)]):
            with patch.object(prod,"BASE",Path(path)):
                rows=[dict(id=str(i),job={}) for i in range(3)]
                result=prod.batch(dict(name="test",jobs=rows))
                self.assertEqual([r["status"] for r in result.values()],["passed","failed","passed"])
if __name__=="__main__":unittest.main()
