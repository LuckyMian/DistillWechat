import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cloud_key


class CloudKeyTests(unittest.TestCase):
    def test_user_and_profile_scope(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,LOCALAPPDATA=tmp):
            a,b=Path(tmp)/'profile-a',Path(tmp)/'profile-b'
            self.assertEqual(cloud_key.load(a),'')
            cloud_key.save(a,'synthetic-a')
            self.assertFalse(a.exists())
            self.assertEqual(cloud_key.load(a),'synthetic-a')
            self.assertEqual(cloud_key.load(b),'')
            fa,_=cloud_key._location(a)
            fb,_=cloud_key._location(b)
            self.assertNotIn(b'synthetic-a',fa.read_bytes())
            fb.write_bytes(fa.read_bytes())
            with self.assertRaisesRegex(RuntimeError,'解密'):
                cloud_key.load(b)
            cloud_key.save(b,'synthetic-b')
            cloud_key.save(a,'synthetic-new')
            self.assertEqual(cloud_key.load(a),'synthetic-new')
            cloud_key.clear(a)
            cloud_key.clear(a)
            self.assertEqual(cloud_key.load(a),'')
            self.assertEqual(cloud_key.load(b),'synthetic-b')

    @patch('cloud_key.http.client.HTTPSConnection')
    def test_read_only_check(self,connection):
        conn=connection.return_value
        resp=conn.getresponse.return_value
        resp.status=200
        resp.read.return_value=b'{"data":[{"id":"deepseek-flash"}]}'
        self.assertIn('deepseek-flash',cloud_key.test('synthetic'))
        connection.assert_called_once_with('api.deepseek.com',timeout=15)
        conn.request.assert_called_once_with('GET','/models',headers={'Authorization':'Bearer synthetic'})
        conn.close.assert_called_once()
        resp.read.return_value=b'{"data":[{"id":"other"}]}'
        with self.assertRaisesRegex(RuntimeError,'没有 deepseek-flash'):
            cloud_key.test('synthetic')

    @patch('cloud_key.http.client.HTTPSConnection')
    def test_no_secrets_in_errors(self,connection):
        conn=connection.return_value
        resp=conn.getresponse.return_value
        resp.read.return_value=b'synthetic'
        for status in (401,402,403,429,500,200):
            resp.status=status
            with self.assertRaises(RuntimeError) as exc:
                cloud_key.test('synthetic')
            self.assertNotIn('synthetic',str(exc.exception))
        conn.request.side_effect=OSError('synthetic')
        with self.assertRaisesRegex(RuntimeError,'网络'):
            cloud_key.test('synthetic')
        connection.reset_mock()
        with self.assertRaisesRegex(RuntimeError,'检查'):
            cloud_key.test('synthetic\r\nheader')
        connection.assert_not_called()
