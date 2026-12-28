from django.contrib.auth import get_user_model
from django.test import TestCase

from individuals.models import Individual


class DashboardProgressColumnTest(TestCase):
    def test_rows_carry_status_url_and_finished_rows_are_full(self):
        user = get_user_model().objects.create_user('dash', password='x')
        done = Individual.objects.create(name='done', user=user, status='populated')
        running = Individual.objects.create(name='run', user=user, status='running')
        self.client.force_login(user)
        r = self.client.get('/dashboard/')
        self.assertEqual(r.status_code, 200)
        page = r.content.decode()
        self.assertIn('<th>Progress</th>', page)
        self.assertIn('/individuals/annotation/%d/status/' % running.id, page)
        self.assertIn('/individuals/annotation/%d/status/' % done.id, page)
        self.assertIn('var IDLE = ["annotated", "populated", "failed", "new"]', page)
