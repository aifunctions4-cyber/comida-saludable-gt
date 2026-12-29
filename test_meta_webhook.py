"""Isolated unit tests for Meta migration, no connection to Instagram or database."""
import ast
import hashlib
import hmac
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parent
FUNCS = {'dividir_mensaje', 'instagram_puede_responder', 'configuracion_mensajes_instagram',
         'enviar_mensaje_instagram', 'enviar_boton_descarga_instagram', 'webhook'}

class MetaWebhookTest(unittest.TestCase):
    def setUp(self):
        module = ast.parse((ROOT / 'bot.py').read_text())
        defs = [node for node in module.body if isinstance(node, ast.FunctionDef) and node.name in FUNCS]
        for d in defs:
            d.decorator_list = []
        self.ns = dict(VERIFY_TOKEN='verify-test', META_APP_SECRET='signature-test',
                       INSTAGRAM_ACCOUNT_ID='123456', INSTAGRAM_ACCESS_TOKEN='old-fake-token',
                       META_UNIFIED_ACCESS_TOKEN='new-fake-token', INSTAGRAM_AUTOMATION_ENABLED=False,
                       INSTAGRAM_TEST_SENDER_ID='987654', HOTMART_SUPPORT='https://consumer.hotmart.com/',
                       hashlib=hashlib, hmac=hmac, requests=SimpleNamespace(post=Mock(return_value=SimpleNamespace(status_code=200))),
                       extraer_url_imagen_instagram=lambda message: 'image.invalid' if message.get('attachments') else None,
                       registrar_mensaje_instagram_una_vez=Mock(return_value=True),
                       obtener_usuario_db=Mock(return_value=None), generar_respuesta=Mock(return_value='Receta de prueba'))
        exec(compile(ast.Module(body=defs, type_ignores=[]), '<bot-functions>', 'exec'), self.ns)

    def request(self, *, sender='987654', entry='123456', recipient='123456', message=None, valid=True):
        data = {'object':'instagram', 'entry':[{'id':entry, 'messaging':[{'sender':{'id':sender}, 'recipient':{'id':recipient}, 'message':message or {'mid':'fake-mid','text':'hola'}}]}]}
        raw = json.dumps(data).encode()
        sig = 'sha256=' + hmac.new(self.ns['META_APP_SECRET'].encode(), raw, hashlib.sha256).hexdigest() if valid else 'wrong'
        self.ns['request'] = SimpleNamespace(method='POST', headers={'X-Hub-Signature-256':sig}, get_data=lambda:raw, get_json=lambda **kw:data)
        return self.ns['webhook']()

    def test_verify_token(self):
        self.ns['request'] = SimpleNamespace(method='GET', args={'hub.mode':'subscribe','hub.verify_token':'verify-test','hub.challenge':'xyz'})
        self.assertEqual(self.ns['webhook'](), ('xyz',200))
        self.ns['request'].args['hub.verify_token']='bad'; self.assertEqual(self.ns['webhook']()[1],403)

    def test_unified_endpoint_and_token(self):
        self.assertEqual(self.ns['configuracion_mensajes_instagram'](), ('https://graph.facebook.com/v27.0/123456/messages','new-fake-token'))
        self.ns['INSTAGRAM_ACCOUNT_ID']=''; self.assertEqual(self.ns['configuracion_mensajes_instagram'](),(None,None))

    def test_legacy_token_never_mixed(self):
        self.ns['META_UNIFIED_ACCESS_TOKEN']=''
        self.assertEqual(self.ns['configuracion_mensajes_instagram'](),('https://graph.instagram.com/v24.0/me/messages','old-fake-token'))

    def test_utf8_bytes(self):
        chunks=self.ns['dividir_mensaje']('🥗'*700)
        self.assertEqual(''.join(chunks),'🥗'*700)
        self.assertTrue(all(len(x.encode())<=900 for x in chunks))

    def test_sig_check(self):
        self.assertEqual(self.request(valid=False)[1],403)
        self.ns['requests'].post.assert_not_called()

    def test_other_brand_ignored(self):
        self.assertEqual(self.request(entry='555')[1],200)
        self.ns['requests'].post.assert_not_called()
        self.ns['obtener_usuario_db'].assert_not_called()

    def test_other_recipient_ignored(self):
        self.request(recipient='555')
        self.ns['requests'].post.assert_not_called()

    def test_customers_disabled_by_default(self):
        self.request(sender='555')
        self.ns['obtener_usuario_db'].assert_not_called()
        self.ns['requests'].post.assert_not_called()

    def test_test_sender_uses_new_endpoint(self):
        self.assertEqual(self.request()[1],200)
        self.ns['requests'].post.assert_called_once()
        args,kw=self.ns['requests'].post.call_args
        self.assertEqual(args[0],'https://graph.facebook.com/v27.0/123456/messages')
        self.assertEqual(kw['headers']['Authorization'],'Bearer new-fake-token')
        self.assertEqual(kw['json']['recipient']['id'],'987654')

    def test_receipt_photo_no_forwarding(self):
        self.request(message={'mid':'photo','attachments':[{'type':'image'}]})
        self.ns['requests'].post.assert_called_once()
        self.assertIn('comprobantes',self.ns['requests'].post.call_args.kwargs['json']['message']['text'])
        self.ns['generar_respuesta'].assert_not_called()

    def test_hotmart_support(self):
        self.request(message={'mid':'purchase','text':'ya compré el ebook'})
        self.assertIn('https://consumer.hotmart.com/',self.ns['requests'].post.call_args.kwargs['json']['message']['text'])
        self.ns['generar_respuesta'].assert_not_called()

    def test_duplicate_ignored(self):
        self.ns['registrar_mensaje_instagram_una_vez'].return_value=False
        self.request(); self.ns['requests'].post.assert_not_called()

    def test_direct_send_guard(self):
        self.assertFalse(self.ns['enviar_mensaje_instagram']('555','no enviar'))
        self.assertFalse(self.ns['enviar_boton_descarga_instagram']('555','https://example.invalid'))
        self.ns['requests'].post.assert_not_called()

    def test_echo_ignored(self):
        self.request(message={'mid':'echo','text':'eco','is_echo':True})
        self.ns['requests'].post.assert_not_called()

if __name__=='__main__': unittest.main()
