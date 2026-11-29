# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import AccessError

SUPER_ADMIN_GROUP = 'woodland_attendance_extend.group_hr_super_admin'


class HrDepartment(models.Model):
    _inherit = 'hr.department'

    allow_auto_attendance = fields.Boolean(
        string='Allow Auto Attendance',
        help='When ticked, HR Administrators can use the Auto-Create Attendance '
             'wizard for employees of this department. Only a Super Admin can '
             'change this setting.',
    )

    def _check_auto_attendance_edit(self):
        if not self.env.su and not self.env.user.has_group(SUPER_ADMIN_GROUP):
            raise AccessError(_('Only a Super Admin can change "Allow Auto Attendance".'))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('allow_auto_attendance') for vals in vals_list):
            self._check_auto_attendance_edit()
        return super().create(vals_list)

    def write(self, vals):
        if 'allow_auto_attendance' in vals:
            self._check_auto_attendance_edit()
        return super().write(vals)


class HrAttendanceCreateLog(models.Model):
    _inherit = 'hr.attendance.create.log'

    source = fields.Selection(
        selection_add=[('auto_wizard', 'Auto-Create Wizard')],
        ondelete={'auto_wizard': 'set default'},
    )
