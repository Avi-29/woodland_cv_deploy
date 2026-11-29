# -*- coding: utf-8 -*-
import re

from odoo import fields, models
from odoo.exceptions import UserError


def _badge_key(badge):
    """Normalise a badge so that '007' and '7' compare as equal."""
    value = (badge or '').strip()
    return str(int(value)) if value.isdecimal() else value.casefold()


def _badge_sort_key(employee):
    """Sort numeric badges numerically, followed by any non-numeric badges."""
    value = (employee.zk_badge_no or '').strip()
    if value.isdecimal():
        return (0, int(value), '')
    return (1, 0, value.casefold())


class HrBadgePrintWizard(models.TransientModel):
    _name = 'hr.badge.print.wizard'
    _description = 'Print Employee ID Badges'

    print_by = fields.Selection(
        [
            ('range', 'Badge No. Range'),
            ('department', 'Department'),
            ('badge_list', 'Comma Separated IDs'),
        ],
        string='Print By',
        required=True,
        default='range',
    )
    badge_no_from = fields.Char(string='From Badge No.')
    badge_no_to = fields.Char(string='To Badge No.')
    department_ids = fields.Many2many(
        'hr.department',
        string='Departments',
        help='Employees in the selected departments and their sub-departments.',
    )
    badge_list = fields.Text(
        string='Badge Nos.',
        help='Badge numbers separated by commas, e.g. 101, 105, 230',
    )

    def _get_employees_by_range(self):
        if not self.badge_no_from or not self.badge_no_to:
            raise UserError('Please enter both From and To badge numbers.')
        try:
            low = int(self.badge_no_from)
            high = int(self.badge_no_to)
        except ValueError:
            raise UserError('Badge numbers must be numeric.')
        if low > high:
            low, high = high, low

        employees = self.env['hr.employee'].search([('zk_badge_no', '!=', False)])
        # zk_badge_no is stored as text, so filter numerically in Python
        # rather than relying on lexicographic string comparison.
        matched = employees.filtered(
            lambda e: e.zk_badge_no.strip().isdecimal()
            and low <= int(e.zk_badge_no) <= high
        ).sorted(key=_badge_sort_key)

        if not matched:
            raise UserError('No employees found with a badge number in that range.')
        return matched

    def _get_employees_by_department(self):
        if not self.department_ids:
            raise UserError('Please select at least one department.')
        departments = self.env['hr.department'].search([
            ('id', 'child_of', self.department_ids.ids),
        ])
        matched = self.env['hr.employee'].search([
            ('department_id', 'in', departments.ids),
            ('zk_badge_no', '!=', False),
        ]).sorted(key=_badge_sort_key)

        if not matched:
            raise UserError('No employees with a badge number found in the selected departments.')
        return matched

    def _get_employees_by_list(self):
        tokens = [t for t in re.split(r'[,\s]+', self.badge_list or '') if t]
        if not tokens:
            raise UserError('Please enter at least one badge number.')

        employees = self.env['hr.employee'].search([('zk_badge_no', '!=', False)])
        ids_by_badge = {}
        for employee in employees:
            ids_by_badge.setdefault(_badge_key(employee.zk_badge_no), []).append(employee.id)

        # Keep the order typed by the user and ignore repeated entries.
        keys = list(dict.fromkeys(_badge_key(t) for t in tokens))
        missing = [k for k in keys if k not in ids_by_badge]
        if missing:
            raise UserError('No employee found for badge no.: %s' % ', '.join(missing))

        ordered_ids = [emp_id for key in keys for emp_id in ids_by_badge[key]]
        return self.env['hr.employee'].browse(ordered_ids)

    def _get_employees(self):
        self.ensure_one()
        if self.print_by == 'department':
            return self._get_employees_by_department()
        if self.print_by == 'badge_list':
            return self._get_employees_by_list()
        return self._get_employees_by_range()

    def action_print_badges(self):
        employees = self._get_employees()
        return self.env.ref(
            'woodland_attendance_extend.action_report_hr_id_card_a4'
        ).report_action(employees)
