import unittest
import os
import shutil
import sys

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from media_processor import MediaCollector

class TestMediaCollector(unittest.TestCase):
    def setUp(self):
        self.download_dir = "test_downloads"
        self.collector = MediaCollector(download_base_dir=self.download_dir)

    def tearDown(self):
        if os.path.exists(self.download_dir):
            shutil.rmtree(self.download_dir)

    def test_sanitize_filename(self):
        filename = "Test: File / Name?"
        sanitized = self.collector._sanitize_filename(filename)
        self.assertEqual(sanitized, "Test File  Name")

    def test_folder_creation(self):
        title = "NewJeans Comeback"
        folder = self.collector._get_news_folder(title)
        self.assertTrue(os.path.exists(folder))
        self.assertIn("NewJeans Comeback", folder)

if __name__ == '__main__':
    unittest.main()
