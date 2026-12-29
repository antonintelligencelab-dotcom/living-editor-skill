"""Independent response validator regression tests; no editorial answer keys."""
import importlib.util
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
import io, json
from urllib.parse import parse_qs, urlparse

SCRIPT=Path(__file__).resolve().parents[1]/'scripts'/'wiki_revision.py'
spec=importlib.util.spec_from_file_location('wiki_revision_v012',SCRIPT)
mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
NOW=datetime(2026,11,1,18,0,0,tzinfo=timezone.utc)

def fixture(now="2026-11-01T18:00:00Z", content="== Введение ==\n"+"Реальные наблюдения текста. "*100, title=None):
 return {'curtimestamp':now,'query':{'pages':[{'title':title or mod.PAGE,'revisions':[{'revid':155487940,'timestamp':'2026-10-08T08:11:46Z','size':len(content.encode('utf-8')),'slots':{'main':{'contentmodel':'wikitext','contentformat':'text/x-wiki','content':content}}}]}]}}

class LiveSourceTests(unittest.TestCase):
 def test_one_response_binds_text_revision_and_server_time(self):
  obj=mod.extract_current_source(fixture(),now=NOW)
  self.assertEqual(obj['revision_id'],155487940)
  self.assertIn('Введение',obj['article_text'])
  self.assertEqual(obj['api_query_utc'],'2026-11-01T18:00:00Z')
  self.assertEqual(obj['revision_match'],'VERIFIED')
  self.assertEqual(obj['freshness_status'],'VERIFIED')
  self.assertEqual(obj['article_size_bytes'],len(obj['article_text'].encode('utf-8')))
  self.assertEqual(obj['read_at_utc'],'2026-11-01T18:00:00Z')
 def test_stale_cache_timestamp_rejected(self):
  with self.assertRaisesRegex(ValueError,'stale|Stale|стар'): mod.extract_current_source(fixture(now='2026-10-31T18:00:00Z'),now=NOW)
 def test_future_server_clock_rejected(self):
  with self.assertRaises(ValueError): mod.extract_current_source(fixture(now='2026-11-01T18:09:00Z'),now=NOW)
 def test_missing_article_content_rejected(self):
  with self.assertRaises(ValueError): mod.extract_current_source(fixture(content=''),now=NOW)
 def test_nonempty_truncated_article_rejected(self):
  x=fixture()
  x['query']['pages'][0]['revisions'][0]['slots']['main']['content'] = x['query']['pages'][0]['revisions'][0]['slots']['main']['content'][:1100]
  with self.assertRaisesRegex(ValueError,'byte size'): mod.extract_current_source(x,now=NOW)
 def test_missing_or_bool_revision_size_rejected(self):
  x=fixture()
  x['query']['pages'][0]['revisions'][0]['size']=True
  with self.assertRaises(ValueError): mod.extract_current_source(x,now=NOW)
 def test_wrong_title_rejected(self):
  with self.assertRaises(ValueError): mod.extract_current_source(fixture(title='Другая статья'),now=NOW)
 def test_revision_in_future_rejected(self):
  x=fixture(); x['query']['pages'][0]['revisions'][0]['timestamp']='2026-11-02T08:00:00Z'
  with self.assertRaises(ValueError): mod.extract_current_source(x,now=NOW)
 def test_invalid_revision_id_bool_rejected(self):
  x=fixture(); x['query']['pages'][0]['revisions'][0]['revid']=True
  with self.assertRaises(ValueError): mod.extract_current_source(x,now=NOW)
 def test_http_request_uses_single_source_binding_query(self):
  captured={}
  def fake_open(req,timeout):
   captured['url']=req.full_url;captured['timeout']=timeout
   return io.BytesIO(json.dumps(fixture()).encode())
  with patch.object(mod,'urlopen',side_effect=fake_open):
   got=mod.fetch_current_source(timeout=6,now=NOW)
  q=parse_qs(urlparse(captured['url']).query)
  self.assertEqual(q['rvprop'],['ids|timestamp|size|content'])
  self.assertEqual(q['curtimestamp'],['1'])
  self.assertEqual(q['rvslots'],['main'])
  self.assertEqual(q['maxage'],['0'])
  self.assertEqual(captured['timeout'],6)
  self.assertEqual(got['revision_match'],'VERIFIED')
 def test_missing_query_time_is_fail_closed(self):
  x=fixture(); x.pop('curtimestamp')
  with self.assertRaises(ValueError): mod.extract_current_source(x,now=NOW)
 def test_bad_json_schema_is_fail_closed(self):
  with self.assertRaises(ValueError): mod.extract_current_source({'query':{'pages':[]}},now=NOW)

if __name__=='__main__':unittest.main()
