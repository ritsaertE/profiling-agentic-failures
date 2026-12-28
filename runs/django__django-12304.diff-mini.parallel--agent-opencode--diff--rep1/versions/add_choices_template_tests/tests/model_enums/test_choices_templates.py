from django.db import models
from django.template import Context, Template
from django.test import SimpleTestCase


class YearInSchool(models.TextChoices):
    FRESHMAN = 'FR', 'Freshman'
    SOPHOMORE = 'SO', 'Sophomore'


class Grade(models.IntegerChoices):
    LOW = 1, 'Low'
    HIGH = 2, 'High'


class ChoicesTemplateTests(SimpleTestCase):
    def test_choices_in_templates(self):
        template = Template(
            '{% if year == YearInSchool.FRESHMAN %}text{% endif %}'
            '{% if grade == Grade.HIGH %}int{% endif %}'
        )
        context = Context({
            'year': YearInSchool.FRESHMAN,
            'grade': Grade.HIGH,
            'YearInSchool': YearInSchool,
            'Grade': Grade,
        })
        self.assertEqual(template.render(context), 'textint')
