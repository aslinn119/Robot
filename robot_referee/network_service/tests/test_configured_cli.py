import contextlib,importlib.util,io,json,os,re,tempfile,unittest,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vendor_d.configured_rules import Rules,COMPARISONS

class ConfiguredCliTests(unittest.TestCase):
 def test_create_request_includes_unique_process_instance_without_printing_token(self):
  path=Path(__file__).resolve().parents[1]/'tools/open_configured_game.py'
  spec=importlib.util.spec_from_file_location('configured_cli_test',path);cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
  with tempfile.TemporaryDirectory() as temp:
   rule=Path(temp)/'rule.json';rule.write_text(json.dumps(Rules('player_hides',5,1,COMPARISONS).document()),encoding='utf-8')
   requests=[]
   def open_request(request,timeout):
    requests.append(request);return io.BytesIO(b'{"ok":true,"data":{}}')
   output=io.StringIO()
   with patch.dict(os.environ,{'ROBAN_TOKEN_C':'cli-synthetic-secret'}),patch.object(cli.sys,'argv',['open_configured_game.py','--server','http://127.0.0.1:18781','--rule',str(rule),'--yes']),patch.object(cli,'urlopen',side_effect=open_request),contextlib.redirect_stdout(output):
    cli.main();cli.main()
   ids=[r.get_header('X-roban-instance') for r in requests]
   self.assertTrue(all(re.fullmatch('[0-9a-f]{32}',value or '') for value in ids));self.assertNotEqual(ids[0],ids[1]);self.assertNotIn('cli-synthetic-secret',output.getvalue())

if __name__=='__main__':unittest.main()
