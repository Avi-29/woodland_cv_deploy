"""
Remove broken employee pictures ("Binary file" on the kanban).

Odoo's generated SVG initials were pushed to devices as if they were photos,
and saved back on the employee when a device returned them. That save ran as
the public user, so Odoo stored them as text/plain, which browsers won't
display. Only pictures that are both text/plain and SVG are removed, with their
resized copies.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    attachments = env['ir.attachment'].search([
        ('mimetype', '=', 'text/plain'),
        '|',
        '&', ('res_model', '=', 'hr.employee'), ('res_field', '=like', 'image_%'),
        '&', ('res_model', '=', 'zk.enrolled.user'), ('res_field', '=', 'pending_photo'),
    ])
    broken = attachments.filtered(
        lambda a: (a.raw or b'').lstrip().startswith((b'<?xml', b'<svg'))
        and b'<svg' in a.raw)
    employee_ids = set(broken.filtered(lambda a: a.res_model == 'hr.employee').mapped('res_id'))
    skipped = len(attachments) - len(broken)
    # The resized copies of a broken picture are the same SVG, but may have kept
    # their image type: remove every size so none of them is left behind.
    main_ids = broken.filtered(
        lambda a: a.res_model == 'hr.employee' and a.res_field == 'image_1920').mapped('res_id')
    broken |= env['ir.attachment'].search([
        ('res_model', '=', 'hr.employee'),
        ('res_field', 'in', ['image_1920', 'image_1024', 'image_512', 'image_256', 'image_128']),
        ('res_id', 'in', main_ids),
    ])
    broken.unlink()
    if employee_ids:
        # Image URLs carry write_date: change it so browsers drop the cached one.
        cr.execute(
            "UPDATE hr_employee SET write_date = now() at time zone 'UTC' WHERE id IN %s",
            [tuple(employee_ids)])

    # base64 of "<?xml" / "<svg"
    cr.execute("""
        UPDATE zk_device_command
           SET state = 'cancelled', error_msg = 'SVG initials are not a photo'
         WHERE state = 'pending'
           AND command_type = 'enroll_userpic'
           AND (command_string LIKE '%Content=PD94bW%' OR command_string LIKE '%Content=PHN2Z%')
    """)
    _logger.info(
        'ZK photo cleanup: %s employee(s) fixed, %s text/plain file(s) left alone, '
        '%s pending command(s) cancelled', len(employee_ids), skipped, cr.rowcount)
