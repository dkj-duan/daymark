"""云客户端配置校验 + 日志脱敏重写后的形态覆盖（不真连云端）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import cloud
from vigil.cloud import CloudError, build_client
from vigil.vigil_logging import redact

_HAS_OSS2 = cloud.sdk_available()


class BuildClientTest(unittest.TestCase):
    def test_missing_keys_message(self):
        with self.assertRaises(CloudError) as ctx:
            build_client({"provider": "oss", "bucket": "my-bucket"})
        self.assertIn("AccessKey", str(ctx.exception))

    def test_missing_bucket_message(self):
        with self.assertRaises(CloudError) as ctx:
            build_client({"provider": "oss", "access_key_id": "a",
                          "access_key_secret": "b"})
        self.assertIn("桶名", str(ctx.exception))

    def test_unsupported_provider(self):
        with self.assertRaises(CloudError) as ctx:
            build_client({"provider": "s3", "access_key_id": "a",
                          "access_key_secret": "b", "bucket": "bkt"})
        self.assertIn("不支持", str(ctx.exception))

    @unittest.skipUnless(_HAS_OSS2, "需要 oss2")
    def test_endpoint_normalization(self):
        cli = cloud.OssClient({"access_key_id": "a", "access_key_secret": "b",
                               "bucket": "my-bucket-01", "region": "cn-shenzhen"})
        self.assertEqual(cli.endpoint, "https://oss-cn-shenzhen.aliyuncs.com")
        cli2 = cloud.OssClient({"access_key_id": "a", "access_key_secret": "b",
                                "bucket": "my-bucket-01", "region": ""})
        self.assertIn("oss-cn-hangzhou", cli2.endpoint)   # 缺省回落

    @unittest.skipUnless(_HAS_OSS2, "需要 oss2")
    def test_invalid_bucket_caught_locally(self):
        """oss2 在本地校验桶名（3-63 位），不联网也能发现手误。"""
        with self.assertRaises(CloudError) as ctx:
            build_client({"access_key_id": "a", "access_key_secret": "b",
                          "bucket": "x"})
        self.assertIn("配置无法使用", str(ctx.exception))


class RedactTest(unittest.TestCase):
    """脱敏正则重写后的回归：无引号 / 引号 / 签名头 / URL 参数四种形态。"""

    def test_quoted_json(self):
        self.assertEqual(redact('{"api_key": "sk-secret", "port": 8686}'),
                         '{"api_key": "***", "port": 8686}')

    def test_unquoted_log_line(self):
        out = redact("access_key_secret=LTAI5tAbc status=200")
        self.assertEqual(out, "access_key_secret=*** status=200")

    def test_authorization_header(self):
        out = redact("Authorization: OSS4-HMAC-SHA256 Credential=AK/2026/x extra")
        self.assertEqual(out, "Authorization: *** Credential=*** extra")

    def test_url_query_params(self):
        out = redact("GET https://b.oss.aliyuncs.com/daymark/sp/v1/meta.json"
                     "?Signature=abc&OSSAccessKeyId=LTAI&Expires=9 HTTP/1.1")
        self.assertNotIn("abc", out)
        self.assertNotIn("LTAI", out)
        self.assertIn("Signature=***", out)
        self.assertIn("OSSAccessKeyId=***", out)

    def test_empty_value_kept(self):
        self.assertEqual(redact("password= ,下一项"), "password= ,下一项")

    def test_chinese_key(self):
        self.assertEqual(redact('{"smtp授权码": "pass123"}'), '{"smtp授权码": "***"}')

    def test_normal_text_untouched(self):
        s = "用户 signature 字段说明文档，sign= 不是键值敏感场景"
        self.assertIn("说明文档", redact(s))


if __name__ == "__main__":
    unittest.main()
