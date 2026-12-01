from odoo import models, fields, api,_
from odoo.exceptions import ValidationError
from datetime import timedelta
import pytz



class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    # Removed: shift_group (A/B/C/general) — no more roster groups

    worker_type = fields.Selection([
        ('daily', 'Daily Worker'),
        ('regular', 'Regular Worker'),
    ], default='regular', string="Worker Type")

    is_12_hour_shift = fields.Boolean(
        string="12-Hour Shift Employee",
        help="Enable for employees who work Day (06:00-18:00) or Night (18:00-06:00) "
             "12-hour shifts. This resolves check-in window overlaps at boundaries "
             "between those two shifts."
    )

    @api.constrains('override_shift_time', 'shift_start_time')
    def _check_shift_start_time(self):
        for emp in self.sudo():
            if emp.override_shift_time and not 0 <= round(emp.shift_start_time * 60) < 24 * 60:
                raise ValidationError(_('Shift Start Time must be between 00:00 and 23:59.'))

    def _attendance_action_change(self, geo_information=None):
        # Tag the creation log with where the check-in came from (mobile/kiosk/systray).
        mode = (geo_information or {}).get('mode')
        source = mode if mode in ('mobile', 'kiosk', 'systray') else 'system'
        return super(HrEmployee, self.with_context(attendance_log_source=source)
                     )._attendance_action_change(geo_information)

    section_id = fields.Many2one(
        'hr.section', string="Section", index=True, tracking=True,
        domain="['|', ('department_id', '=', False), ('department_id', '=', department_id)]")
    is_ot_eligible =fields.Boolean(string="Eligible For OT", default=True)
    is_late_eligible = fields.Boolean(
        string="Eligible For Late Marking", default=True,
        help="If disabled, this employee's check-ins are never flagged as late, "
             "regardless of the shift's grace period.")
    # Field-level groups: enforced on every read/write (form, import, RPC), so
    # only Super Admin can see or change these. Server code must use sudo().
    override_shift_time = fields.Boolean(
        string="Override Shift Time", copy=False, tracking=True,
        groups="woodland_attendance_extend.group_hr_super_admin",
        help="Calculate late from this employee's own Shift Start Time instead "
             "of the detected shift's start time.")
    shift_start_time = fields.Float(
        string="Shift Start Time", copy=False, tracking=True,
        groups="woodland_attendance_extend.group_hr_super_admin",
        help="24-hour local time (Asia/Dhaka), e.g. 09:30 or 21:00. The standard "
             "late grace minutes are added to it.")
    fathers_name =fields.Char(string="Fathers's Name")
    mothers_name =fields.Char(string="Mothers's Name")
    joining_date=fields.Date(string="Joining Date")
    bank_acc_no=fields.Char(string="Bank Account No.")
    bank_name=fields.Char(string="Bank Name")
    hours_last_month = fields.Float(compute='_compute_hours_last_month_over',store=True)
    blood_group=fields.Char()
    day_off_day = fields.Selection([
        ('0', 'Monday'),
        ('1', 'Tuesday'),
        ('2', 'Wednesday'),
        ('3', 'Thursday'),
        ('4', 'Friday'),
        ('5', 'Saturday'),
        ('6', 'Sunday'),
    ], string="Weekly Day Off",
        help="Recurring weekly day off (e.g. Friday). "
             "Working days = calendar days − occurrences of this weekday in the period. "
             "Changing this is logged in the Day-Off History below — past dates keep "
             "resolving to whichever day off was active at the time, so changing it "
             "does not retroactively alter already-computed payroll periods.")
    dayoff_history_ids = fields.One2many(
        'hr.employee.dayoff.history', 'employee_id',
        string="Weekly Day-Off History")

    document_count = fields.Integer(
        string="Documents", compute='_compute_document_count')

    # ------------------------------------------------------------------
    # Weekly Day-Off history
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        for emp, vals in zip(employees, vals_list):
            if 'day_off_day' in vals:
                emp._open_dayoff_history_line(
                    vals['day_off_day'],
                    emp.joining_date or fields.Date.context_today(emp),
                )
        return employees

    def write(self, vals):
        if 'day_off_day' in vals:
            explicit_date = self.env.context.get('dayoff_effective_date')
            effective_date = explicit_date or fields.Date.context_today(self)
            for emp in self:
                # With an explicit (possibly back-dated) effective date the
                # history can change even when the current value doesn't.
                if explicit_date or vals['day_off_day'] != emp.day_off_day:
                    emp._log_dayoff_change(vals['day_off_day'], effective_date)
        return super().write(vals)

    def _open_dayoff_history_line(self, day_off_day, date_start):
        self.ensure_one()
        self.env['hr.employee.dayoff.history'].sudo().create({
            'employee_id': self.id,
            'day_off_day': day_off_day,
            'date_start': date_start,
        })

    def _log_dayoff_change(self, new_day_off_day, effective_date):
        """Make `new_day_off_day` the weekly day off from `effective_date`
        onward, so get_day_off_day() keeps resolving earlier dates to
        whichever day off was active back then.

        `effective_date` may be back-dated before the current line's start:
        every line starting on/after it is replaced, and the line covering
        the day before is cut to end there.
        """
        self.ensure_one()
        History = self.env['hr.employee.dayoff.history'].sudo()
        superseded = History.search([
            ('employee_id', '=', self.id),
            ('date_start', '>=', effective_date),
        ])
        # The line in effect on the day before effective_date (it may end
        # exactly then, or run past it).
        covering = History.search([
            ('employee_id', '=', self.id),
            ('date_start', '<', effective_date),
            '|', ('date_end', '=', False),
                 ('date_end', '>=', effective_date - timedelta(days=1)),
        ], limit=1, order='date_start desc')
        superseded.unlink()
        if covering and covering.day_off_day == new_day_off_day:
            # Same day off already in effect the day before — extend it
            # instead of stacking an identical row.
            covering.date_end = False
            return
        if covering:
            covering.date_end = effective_date - timedelta(days=1)
        self._open_dayoff_history_line(new_day_off_day, effective_date)

    def _bonus_rule_source(self):
        """Record that holds this employee's attendance-bonus settings: the
        section, or the department for employees with no section yet."""
        self.ensure_one()
        return self.section_id or self.department_id

    def is_attendance_bonus_eligible(self):
        """True when the employee's section is bonus-eligible: perfect
        attendance earns the bonus and a genuine absence costs 2 days."""
        self.ensure_one()
        source = self._bonus_rule_source()
        return bool(source and source.eligible_for_bonus)

    def is_attendance_bonus_excluded(self):
        """Managers who never get the bonus (the 2x absent cut still
        applies): the department's Manager, or anyone listed under
        "Managers (No Bonus)" on their section."""
        self.ensure_one()
        source = self._bonus_rule_source()
        if self.department_id and self.department_id.manager_id == self:
            return True
        return bool(source) and self in source.bonus_excluded_manager_ids

    def get_day_off_day(self, on_date):
        """Weekly day-off in effect on `on_date` ('0'=Monday..'6'=Sunday, or
        False for "no day off"), following the recorded history. Falls back
        to the live field for dates with no history line (e.g. not yet
        migrated).

        Callers resolving a whole date range (payroll, dashboards) should
        use get_day_off_day_map() instead of calling this in a loop -- one
        query per day adds up fast across a month and many employees.
        """
        self.ensure_one()
        line = self.env['hr.employee.dayoff.history'].sudo().search([
            ('employee_id', '=', self.id),
            ('date_start', '<=', on_date),
            '|', ('date_end', '=', False), ('date_end', '>=', on_date),
        ], limit=1, order='date_start desc')
        return line.day_off_day if line else self.day_off_day

    def get_day_off_day_map(self, date_from, date_to):
        """{date: day_off_day} for every date in [date_from, date_to],
        resolved via history in a single query instead of one query per
        date -- use this instead of get_day_off_day() when iterating a
        date range."""
        self.ensure_one()
        lines = self.env['hr.employee.dayoff.history'].sudo().search([
            ('employee_id', '=', self.id),
            ('date_start', '<=', date_to),
            '|', ('date_end', '=', False), ('date_end', '>=', date_from),
        ], order='date_start')

        day_map = {}
        cursor = date_from
        while cursor <= date_to:
            day_map[cursor] = self.day_off_day
            cursor += timedelta(days=1)

        for line in lines:
            start = max(line.date_start, date_from)
            end = min(line.date_end, date_to) if line.date_end else date_to
            cursor = start
            while cursor <= end:
                day_map[cursor] = line.day_off_day
                cursor += timedelta(days=1)

        return day_map

    @api.depends('attendance_ids.check_in', 'attendance_ids.check_out', 'attendance_ids.worked_hours')
    def _compute_hours_last_month_over(self):
        """
        Compute hours and overtime hours in the current month, if we are the 15th of october, will compute from 1 oct to 15 oct
        """
        now = fields.Datetime.now()
        now_utc = pytz.utc.localize(now)
        for employee in self:
            tz = pytz.timezone(employee.tz or 'UTC')
            now_tz = now_utc.astimezone(tz)
            start_tz = now_tz.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            start_naive = start_tz.astimezone(pytz.utc).replace(tzinfo=None)
            end_tz = now_tz
            end_naive = end_tz.astimezone(pytz.utc).replace(tzinfo=None)

            current_month_attendances = employee.attendance_ids.filtered(
                lambda att: att.check_in >= start_naive and att.check_out and att.check_out <= end_naive
            )
            hours = 0
            overtime_hours = 0
            for att in current_month_attendances:
                hours += att.worked_hours or 0
                overtime_hours += att.validated_overtime_hours or 0
            employee.hours_last_month = round(hours, 2)

    @api.onchange("worker_type")
    def onchange_salary_type(self):
        for rec in self:
            if rec.worker_type=='daily':
                rec.salary_type='daily'
            elif rec.worker_type=='regular':
                rec.salary_type='monthly'


    @api.depends('name', 'zk_badge_no')
    def _compute_display_name(self):
        for rec in self:
            name = rec.name or ''
            if rec.zk_badge_no:
                name += f" ({rec.zk_badge_no})"
            rec.display_name = name

    def action_open_last_month_attendances(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Attendances This Month"),
            "res_model": "hr.attendance",
            "view_mode": "list,form",
            "views": [
                (
                    self.env.ref(
                        'hr_attendance.hr_attendance_employee_simple_tree_view'
                    ).id,
                    "list"
                ),
                (False, "form"),
            ],
            "context": {
                "create": 0,
                "search_default_check_in_filter": 1,
                "default_employee_id": self.id,
                "display_extra_hours": self.display_extra_hours,
            },
            "domain": [('employee_id', '=', self.id)],
        }

    def _get_document_domain(self):
        """Domain matching every ir.attachment uploaded on this employee's
        own record, their Time Off requests (hr.leave), and their ADJUST /
        swap requests (hr.swap) -- the three places documents get attached
        for an employee today."""
        self.ensure_one()
        leave_ids = self.env['hr.leave'].search([('employee_id', '=', self.id)]).ids
        swap_ids = self.env['hr.swap'].search([('employee_id', '=', self.id)]).ids
        return [
            '|', '&', ('res_model', '=', 'hr.employee'), ('res_id', '=', self.id),
            '|', '&', ('res_model', '=', 'hr.leave'), ('res_id', 'in', leave_ids),
                 '&', ('res_model', '=', 'hr.swap'), ('res_id', 'in', swap_ids),
        ]

    def _compute_document_count(self):
        Attachment = self.env['ir.attachment']
        for emp in self:
            emp.document_count = Attachment.search_count(emp._get_document_domain())

    def action_view_employee_documents(self):
        self.ensure_one()
        kanban_view = self.env.ref('woodland_attendance_extend.view_ir_attachment_kanban_woodland_documents')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Documents — %s') % self.name,
            'res_model': 'ir.attachment',
            'view_mode': 'kanban,list,form',
            'views': [(kanban_view.id, 'kanban'), (False, 'list'), (False, 'form')],
            'domain': self._get_document_domain(),
            'context': {'create': False, 'group_by': ['document_section']},
        }

    @api.model
    def name_search(self, name='', domain=None, operator='ilike', limit=100):
        domain = list(domain or [])
        if name:
            domain = ['|', ('name', operator, name), ('zk_badge_no', operator, name)] + domain
        employees = self.search(domain)
        employees = employees.sorted(
            key=lambda e: int(e.zk_badge_no) if e.zk_badge_no and e.zk_badge_no.isdigit() else float('inf'))[:limit]
        return [(emp.id, emp.display_name) for emp in employees]

class HrDepartment(models.Model):
    _inherit = 'hr.department'

    is_morning_shift = fields.Boolean("Morning Shift (7 AM)")
    eligible_for_bonus = fields.Boolean(
        string='Eligible for Attendance Bonus',
        default=True,
        help='Only used for employees with no Section — otherwise the '
             'Section\'s setting applies. If enabled, absent employees lose 2 '
             'days salary per absence (instead of 1). Perfect attendance earns '
             'a 500 bonus.',
    )
    bonus_excluded_manager_ids = fields.Many2many(
        'hr.employee', 'hr_department_bonus_excluded_rel',
        'department_id', 'employee_id',
        string='Managers (No Bonus)',
        domain="[('department_id', '=', id)]",
        help='Managers of this department who never get the attendance bonus '
             '(in addition to the department Manager). They still lose 2 days '
             'salary per absence. Only applies while the employee belongs to '
             'this department.',
    )


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    # Own field (not employee_id with a filter_domain) so the Time Off
    # search views' xpaths on the first employee_id field still hit the
    # real Employee field. Related fields are searchable without storing.
    zk_badge_no = fields.Char(related='employee_id.zk_badge_no', string='Badge No')
