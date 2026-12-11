"""Upgrade smoke test uses temporary source tables in the isolated Django test database."""
import base64
import io
import json
import secrets
import hashlib
from django.db import connection
from django.core.management import call_command
from django.test import TransactionTestCase
from .domain import fixture,profile,LIVE_ID
from .models import Membership,Workspace,PrivateDocument,LegacyImport

class ImportCommandTests(TransactionTestCase):
    def test_import_preserves_balances_hashes_and_private_files(self):
        names=['lendora_workspaces','lendora_accounts','lendora_files']
        # Never overwrite a pre-existing source schema in any external test database.
        if set(names)&set(connection.introspection.table_names()):self.skipTest('Source tables already present')
        salt=secrets.token_hex(16);password='ExistingCustomerTest42';digest=hashlib.scrypt(password.encode(),salt=salt.encode(),n=16384,r=8,p=1,dklen=64).hex()
        d=fixture(False);d['profiles']=[profile('legacy-borrower','Imported Borrower','existing@example.test')];a=fixture()['applications'][1];a['owner']='legacy-borrower';d['applications']=[a]
        try:
            with connection.cursor() as c:
                c.execute('CREATE TABLE lendora_workspaces (id varchar(100),demo boolean,data text,created_at text)');c.execute('CREATE TABLE lendora_accounts (id text,email text,password_hash text,recovery_hash text,failures integer,locked_until timestamp)');c.execute('ALTER TABLE lendora_accounts ADD COLUMN workspace text');c.execute('CREATE TABLE lendora_files (id text,owner text,name text,mime text,content text,workspace text)')
                c.execute('INSERT INTO lendora_workspaces VALUES (%s,%s,%s,%s)',['lendora-live',False,json.dumps(d),'2026-01-01']);c.execute('INSERT INTO lendora_accounts VALUES (%s,%s,%s,%s,%s,%s,%s)',['legacy-borrower','existing@example.test',salt+':'+digest,hashlib.sha256(b'recovery').hexdigest(),0,None,'lendora-live']);c.execute('INSERT INTO lendora_files VALUES (%s,%s,%s,%s,%s,%s)',['DOC-IMPORT','legacy-borrower','private.pdf','application/pdf',base64.b64encode(b'%PDF-1.4\nPrivate import fixture').decode(),'lendora-live'])
            output=io.StringIO();call_command('import_legacy_lending',dry_run=True,stdout=output);self.assertFalse(Workspace.objects.filter(pk=LIVE_ID).exists());call_command('import_legacy_lending',stdout=output);call_command('import_legacy_lending',stdout=output);self.assertEqual(LegacyImport.objects.count(),1);w=Workspace.objects.get(pk=LIVE_ID);self.assertEqual(w.data['applications'][0]['outstanding'],a['outstanding']);self.assertEqual(w.data['applications'][0]['id'],a['id']);self.assertTrue(Membership.objects.get(workspace=w).user.check_password(password));self.assertTrue(bytes(PrivateDocument.objects.get(workspace=w).content).startswith(b'%PDF-'))
        finally:
            with connection.cursor() as c:
                for name in names:c.execute('DROP TABLE IF EXISTS '+name)
