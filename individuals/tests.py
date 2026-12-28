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


class FailureReasonTest(TestCase):
    """A failed sample must tell its owner why, without leaking server paths (sample 47, 2026-12-08)."""

    def setUp(self):
        from django.contrib.auth.models import User
        from individuals.models import Individual
        self.user = User.objects.create_user('owner', password='pw')
        self.ind = Individual.objects.create(user=self.user, name='exome', status='new')

    def test_user_error_messages(self):
        from individuals.tasks import _user_error
        msg = _user_error(RuntimeError('No VEP cache for GRCh37 (expected /pynnotator/pynnotator/data/vep_data/'
                                       'homo_sapiens/115_GRCh37): this server cannot annotate GRCh37 VCFs'))
        self.assertIn('GRCh37 (hg19)', msg)
        self.assertNotIn('/pynnotator', msg)
        self.assertIn('VEP', _user_error(RuntimeError('VEP exited with code 2; see vep/vep.log')))
        other = _user_error(ValueError('/home/raony/dev/secret/path broke'))
        self.assertIn('ValueError', other)
        self.assertNotIn('/home', other)

    def test_annotation_exception_stores_reason_and_rerun_clears_it(self):
        import os
        import shutil
        import tempfile
        from unittest import mock
        from django.test import override_settings
        from individuals.tasks import AnnotateVariants

        base = tempfile.mkdtemp()
        cwd = os.getcwd()
        try:
            folder = os.path.join(base, 'genomes', 'owner', str(self.ind.id))
            os.makedirs(folder)
            with open(os.path.join(folder, 'a.vcf'), 'w') as fh:
                fh.write('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n')
            self.ind.vcf_file.name = 'genomes/owner/%s/a.vcf' % self.ind.id
            self.ind.save()
            boom = mock.Mock(side_effect=RuntimeError('No VEP cache for GRCh37 (expected /x/y)'))
            with override_settings(BASE_DIR=base), \
                    mock.patch('pynnotator.annotator.Annotator', return_value=mock.Mock(run=boom)), \
                    mock.patch('individuals.tasks.PopulateVariants.delay'):
                AnnotateVariants(self.ind.id)
            self.ind.refresh_from_db()
            self.assertEqual(self.ind.status, 'failed')
            self.assertIn('GRCh37', self.ind.error_message)

            def write_output():
                os.makedirs('ann_sample', exist_ok=True)
                with open('ann_sample/annotation.final.vcf', 'w') as fh:
                    fh.write('##fileformat=VCFv4.2\n')
            ok = mock.Mock(side_effect=write_output)
            with override_settings(BASE_DIR=base), \
                    mock.patch('pynnotator.annotator.Annotator', return_value=mock.Mock(run=ok)), \
                    mock.patch('individuals.tasks.PopulateVariants.delay'):
                AnnotateVariants(self.ind.id)
            self.ind.refresh_from_db()
            self.assertEqual(self.ind.status, 'annotated')
            self.assertEqual(self.ind.error_message, '')
        finally:
            os.chdir(cwd)
            shutil.rmtree(base, ignore_errors=True)

    def test_status_api_and_list_show_reason(self):
        self.ind.status = 'failed'
        self.ind.error_message = 'This server cannot annotate GRCh37 (hg19) VCF files yet.'
        self.ind.save()
        self.client.force_login(self.user)
        data = self.client.get('/individuals/annotation/%s/status/' % self.ind.id).json()
        self.assertEqual(data['message'], self.ind.error_message)
        page = self.client.get('/individuals/').content.decode()
        self.assertIn('cannot annotate GRCh37', page)


class HideFromListTest(TestCase):
    """"Hide from list" used to set a flag no page read; it must now actually hide the sample."""

    def setUp(self):
        from django.contrib.auth.models import User
        from individuals.models import Individual
        self.user = User.objects.create_user('owner', password='pw')
        self.keep = Individual.objects.create(user=self.user, name='keep-me', status='populated')
        self.old = Individual.objects.create(user=self.user, name='old-test-run', status='new')
        self.client.force_login(self.user)

    def _hide(self, ind):
        return self.client.post('/individuals/', {'individuals': [ind.id], 'selectionField': 'Hide'})

    def test_hide_removes_from_list_and_hidden_link_shows_it(self):
        self._hide(self.old)
        self.old.refresh_from_db()
        self.assertFalse(self.old.is_featured)
        page = self.client.get('/individuals/').content.decode()
        self.assertIn('keep-me', page)
        self.assertNotIn('old-test-run', page)
        self.assertIn('Show 1 hidden sample', page)
        page = self.client.get('/individuals/?hidden=1').content.decode()
        self.assertIn('old-test-run', page)
        self.assertIn('(hidden)', page)

    def test_show_brings_it_back(self):
        self._hide(self.old)
        self.client.post('/individuals/', {'individuals': [self.old.id], 'selectionField': 'Show'})
        page = self.client.get('/individuals/').content.decode()
        self.assertIn('old-test-run', page)
        self.assertNotIn('hidden sample', page)

    def test_cannot_hide_someone_elses_sample(self):
        from django.contrib.auth.models import User
        from individuals.models import Individual
        other = Individual.objects.create(user=User.objects.create_user('other', password='pw'), name='theirs')
        self._hide(other)
        other.refresh_from_db()
        self.assertTrue(other.is_featured)


class DownloadVcfTest(TestCase):
    """The download used to gunzip a .vcf.gz into memory and send text under the .gz name."""

    def setUp(self):
        import gzip
        import os
        import shutil
        import tempfile
        from django.conf import settings
        from django.contrib.auth import get_user_model
        from individuals.models import Individual
        User = get_user_model()
        self.owner = User.objects.create_user('dl-owner', password='x')
        self.other = User.objects.create_user('dl-other', password='x')
        root = os.path.join(settings.BASE_DIR, 'genomes')
        os.makedirs(root, exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix='test-download-', dir=root)
        self.addCleanup(shutil.rmtree, self.dir)
        self.vcf = os.path.join(self.dir, 'sample.vcf.gz')
        with gzip.open(self.vcf, 'wb') as f:
            f.write(b'##fileformat=VCFv4.2\n')
        with open(os.path.join(self.dir, 'annotation.final.vcf.zip'), 'wb') as f:
            f.write(b'PK\x03\x04zip')
        rel = os.path.relpath(self.vcf, settings.BASE_DIR)
        self.rel_ind = Individual.objects.create(name='rel', user=self.owner, vcf_file=rel)
        self.abs_ind = Individual.objects.create(name='abs', user=self.owner, vcf_file=self.vcf)

    def get(self, user, url):
        self.client.force_login(user)
        r = self.client.get(url)
        body = b''.join(r.streaming_content) if getattr(r, 'streaming', False) else r.content
        return r, body

    def test_owner_gets_exact_gzip_bytes(self):
        raw = open(self.vcf, 'rb').read()
        for ind in (self.rel_ind, self.abs_ind):
            r, body = self.get(self.owner, '/individuals/download/%d/' % ind.id)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(body, raw)
            self.assertEqual(body[:2], b'\x1f\x8b')
            self.assertIn('sample.vcf.gz', r['Content-Disposition'])

    def test_annotated_zip(self):
        r, body = self.get(self.owner, '/individuals/download_annotated/%d/' % self.rel_ind.id)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(body, b'PK\x03\x04zip')
        self.assertIn('sample.annotated.mendelmd.vcf.zip', r['Content-Disposition'])

    def test_other_user_404(self):
        r, _ = self.get(self.other, '/individuals/download/%d/' % self.rel_ind.id)
        self.assertEqual(r.status_code, 404)

    def test_missing_or_outside_file_404(self):
        from individuals.models import Individual
        missing = Individual.objects.create(name='m', user=self.owner, vcf_file='genomes/nope/1/x.vcf.gz')
        outside = Individual.objects.create(name='o', user=self.owner, vcf_file='/etc/passwd')
        traversal = Individual.objects.create(name='t', user=self.owner, vcf_file='genomes/../manage.py')
        for ind in (missing, outside, traversal):
            r, _ = self.get(self.owner, '/individuals/download/%d/' % ind.id)
            self.assertEqual(r.status_code, 404, ind.vcf_file.name)
