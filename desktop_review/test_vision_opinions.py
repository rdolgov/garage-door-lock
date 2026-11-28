import base64
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from desktop_review import vision_opinions as vision


def fixture(path):
    image = Image.new('RGB', (200, 150), 'gray')
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 10, 184, 114), fill='skyblue', outline='white', width=7)
    draw.line((16, 114, 184, 114), fill='yellow', width=3)
    exif = Image.Exif()
    exif[305] = 'private-device-name'
    image.save(path, exif=exif)


def response(model, state='open_clear', reason='The open threshold appears empty.'):
    return {'model': model, 'status': 'completed', 'output': [
        {'type': 'message', 'role': 'assistant', 'content': [
            {'type': 'output_text', 'text': json.dumps({'state': state, 'reason': reason})}]}]}


class VisionOpinionsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'private-name.jpg'
        fixture(self.path)
        keys = patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
        keys.start()
        self.addCleanup(keys.stop)

    def test_two_separate_image_only_requests_and_clean_pixels(self):
        for model in vision.REVIEW_MODELS:
            with self.subTest(model=model), patch.object(vision.http.client, 'HTTPSConnection') as connect:
                conn = connect.return_value
                reply = conn.getresponse.return_value
                reply.status = 200
                reply.read.return_value = json.dumps(response(model)).encode()
                result = vision.review_image(self.path, model)
                self.assertEqual(result, {'model': model, 'state': 'open_clear',
                                          'reason': 'The open threshold appears empty.'})
                connect.assert_called_once_with('api.openai.com', timeout=40)
                method, route, body, headers = conn.request.call_args.args
                self.assertEqual((method, route, headers['Authorization']), ('POST', '/v1/responses', 'Bearer test-key'))
                self.assertNotIn(b'private-name', body)
                payload = json.loads(body)
                self.assertEqual(payload['model'], model)
                self.assertEqual((payload['tools'], payload['tool_choice'], payload['store']), ([], 'none', False))
                turn, = payload['input']
                prompt, image_part = turn['content']
                self.assertEqual(prompt, {'type': 'input_text', 'text': vision._PROMPT})
                jpeg = base64.b64decode(image_part['image_url'].removeprefix('data:image/jpeg;base64,'))
                self.assertNotIn(b'private-device-name', jpeg)
                with Image.open(io.BytesIO(jpeg)) as decoded:
                    self.assertEqual(decoded.size, (200, 150))
                    self.assertFalse(decoded.getexif())
                conn.close.assert_called_once()
        self.assertEqual(len(set(vision.REVIEW_MODELS)), 2)

    def test_refusal_wrong_model_invalid_label_and_unbounded_reason_rejected(self):
        model = vision.REVIEW_MODELS[0]
        refusal = response(model)
        refusal['output'][0]['content'] = [{'type': 'refusal', 'refusal': 'example'}]
        for reply in (refusal, response('unexpected'), response(model, state='looks_ok'),
                      response(model, reason='x' * 241)):
            with self.subTest(reply=reply), patch.object(vision, '_send', return_value=reply):
                with self.assertRaisesRegex(RuntimeError, 'valid image opinion'):
                    vision.review_image(self.path, model)

    def test_unsupported_model_and_missing_credential_make_no_network_request(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': ''}), patch.object(vision, '_send') as send:
            self.assertFalse(vision.review_available())
            with self.assertRaisesRegex(ValueError, 'Unsupported'):
                vision.review_image(self.path, 'unexpected')
            with self.assertRaisesRegex(RuntimeError, 'OPENAI_API_KEY'):
                vision.review_image(self.path, vision.REVIEW_MODELS[0])
            send.assert_not_called()

    def test_auth_errors_do_not_leak_provider_body_or_follow_redirects(self):
        for status in (307, 401, 429):
            with self.subTest(status=status), patch.object(vision.http.client, 'HTTPSConnection') as connect:
                conn = connect.return_value
                reply = conn.getresponse.return_value
                reply.status = status
                with self.assertRaises(RuntimeError) as error:
                    vision.review_image(self.path, vision.REVIEW_MODELS[0])
                self.assertNotIn('test-key', str(error.exception))
                reply.read.assert_not_called()
                self.assertEqual(conn.request.call_count, 1)
