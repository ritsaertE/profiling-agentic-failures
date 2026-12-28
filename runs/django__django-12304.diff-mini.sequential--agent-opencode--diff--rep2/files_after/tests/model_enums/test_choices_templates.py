from django.db import models
from django.template import Context, Template
from django.test import SimpleTestCase


class YearInSchool(models.TextChoices):
    FRESHMAN = 'FR'
    SOPHOMORE = 'SO'


class Grade(models.IntegerChoices):
    LOW = 1
    HIGH = 2


class ChoicesTemplateTests(SimpleTestCase):
    def test_choices_in_template(self):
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

        self.assertTrue(YearInSchool.do_not_call_in_templates)
        self.assertTrue(Grade.do_not_call_in_templates)
        self.assertNotIn('do_not_call_in_templates', YearInSchool.__members__)
        self.assertNotIn('do_not_call_in_templates', Grade.__members__)
