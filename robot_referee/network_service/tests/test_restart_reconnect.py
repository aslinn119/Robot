import json,unittest
from uuid import uuid4
import test_cleanup_reconnect as fixtures
from network_v1.managed import ManagedCoordinator
from network_v1.transport import ProtocolError

class RestartReconnectTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ReconnectTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
 def reboot(self):
  f=self.f;f.c=ManagedCoordinator({r:'reconnect-'+r for r in 'ABCD'},f.c.directory,clock=lambda:f.now)
 def test_all_old_clients_rejected_even_without_any_game(self):
  f=self.f;ids={r:uuid4().hex for r in 'ABD'}
  for r,i in ids.items():f.beat(r,i)
  self.reboot();self.assertEqual(f.c.health()['modules'],dict(A='offline',B='offline',D='offline'))
  for r,i in ids.items():
   with self.assertRaises(ProtocolError) as e:f.beat(r,i)
   self.assertEqual(e.exception.code,'INSTANCE_RETIRED')
   f.beat(r,uuid4().hex)
  self.assertEqual(f.c.health()['modules'],dict(A='ready',B='ready',D='ready'))
 def test_every_restart_requires_another_new_id(self):
  f=self.f;old=uuid4().hex;f.beat('A',old);self.reboot();new=uuid4().hex;f.beat('A',new);self.reboot()
  for i in (old,new):
   with self.assertRaises(ProtocolError):f.beat('A',i)
  f.beat('A',uuid4().hex)
 def test_migration_fence_retires_live_old_version_ids(self):
  f=self.f;i=uuid4().hex;f.c.directory.mkdir(parents=True,exist_ok=True)
  f.c._save();(f.c.directory/'restart_instance_fence.json').write_text(json.dumps(dict(module_bindings={'B':i})),encoding='utf-8')
  self.reboot()
  with self.assertRaises(ProtocolError):f.beat('B',i)
  f.beat('B',uuid4().hex)

if __name__=='__main__':unittest.main()
