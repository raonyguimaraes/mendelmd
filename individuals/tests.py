from individuals.tasks import _copy_first_vcf_from_tar

from django.test import TestCase

# Create your tests here.


class TarExtractionSafetyTest(TestCase):
    """A .tar.gz member must never be written to its own declared path.

    _copy_first_vcf_from_tar() copies the first regular *.vcf member through
    extractfile() rather than tar.extract(), so a member named "../evil.vcf"
    writes only to the target the caller chose. This test pins that.
    """

    def test_member_path_traversal_writes_only_to_target(self):
        import io
        import os
        import tarfile
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tar_path = os.path.join(tmp, 'evil.tar.gz')
            payload = b'##fileformat=VCFv4.2\n'

            with tarfile.open(tar_path, 'w:gz') as tar:
                info = tarfile.TarInfo(name='../evil.vcf')
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))

            target_dir = os.path.join(tmp, 'out')
            os.makedirs(target_dir, exist_ok=True)
            target = os.path.join(target_dir, 'sample.vcf')

            found = _copy_first_vcf_from_tar(tar_path, target)

            self.assertTrue(found)
            with open(target, 'rb') as handle:
                self.assertEqual(handle.read(), payload)
            # The traversal path must not exist anywhere outside the target.
            self.assertFalse(os.path.exists(os.path.join(tmp, 'evil.vcf')))
            self.assertFalse(os.path.exists(os.path.join(os.path.dirname(tmp), 'evil.vcf')))


class AnnotationLockTest(TestCase):
    """AnnotateVariants must never run twice at once for the same individual.

    Concurrent runs share one folder and each starts with rm -rf ann_*, so they
    destroy each other's files (seen in production on 2026-12-10).
    """

    def test_second_holder_is_refused_until_first_releases(self):
        import tempfile
        from individuals.tasks import _annotation_lock

        with tempfile.TemporaryDirectory() as path:
            with _annotation_lock(path) as first:
                self.assertTrue(first)
                with _annotation_lock(path) as second:
                    self.assertFalse(second)
            with _annotation_lock(path) as again:
                self.assertTrue(again)

    def test_lock_is_released_when_holder_is_killed(self):
        import os
        import signal
        import subprocess
        import sys
        import tempfile
        from individuals.tasks import _annotation_lock

        holder = (
            'import fcntl, os, sys, time\n'
            'h = open(os.path.join(sys.argv[1], ".annotate.lock"), "w")\n'
            'fcntl.flock(h, fcntl.LOCK_EX)\n'
            'print("locked", flush=True)\n'
            'time.sleep(60)\n'
        )
        with tempfile.TemporaryDirectory() as path:
            proc = subprocess.Popen([sys.executable, '-c', holder, path], stdout=subprocess.PIPE)
            try:
                self.assertEqual(proc.stdout.readline().strip(), b'locked')
                with _annotation_lock(path) as acquired:
                    self.assertFalse(acquired)
                os.kill(proc.pid, signal.SIGKILL)
                proc.wait(timeout=10)
                with _annotation_lock(path) as acquired:
                    self.assertTrue(acquired)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.stdout.close()

    def test_duplicate_request_is_skipped_without_running(self):
        import tempfile
        from unittest import mock
        from individuals import tasks

        with tempfile.TemporaryDirectory() as path:
            with mock.patch.object(tasks, 'get_object_or_404', return_value=object()), \
                 mock.patch.object(tasks, '_individual_path', return_value=path), \
                 mock.patch.object(tasks, '_annotate_variants', return_value='ran') as run:
                with tasks._annotation_lock(path):
                    self.assertEqual(tasks.AnnotateVariants(52), 'skipped: already running')
                run.assert_not_called()
                self.assertEqual(tasks.AnnotateVariants(52), 'ran')
                run.assert_called_once_with(52)
