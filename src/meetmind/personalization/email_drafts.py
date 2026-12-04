"""Deterministic participant email draft rendering."""

from html import escape
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from meetmind.personalization.context_pack import ContextPack

EMAIL_WRITING_GUIDELINES = """Write concise, recipient-focused meeting follow-ups.

State only information supplied in the context pack. Lead with the meeting outcome,
use informative headings, avoid repeating the overview in a list, and make a
recipient's action items easy to scan. Keep the tone professional and warm.
"""


class EmailDraft(BaseModel):
    """A reviewable email draft independent of any delivery provider."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: UUID
    person_id: UUID
    recipient: str
    kind: Literal["present", "absent"]
    subject: str = Field(min_length=1)
    body_text: str = Field(min_length=1)
    body_html: str = Field(min_length=1)


def render_email_draft(pack: ContextPack, meeting_title: str) -> EmailDraft:
    """Render a polished, recipient-focused multipart email draft."""

    kind: Literal["present", "absent"] = "present" if pack.attended else "absent"
    greeting = f"Hi {pack.person_name},"
    opening = (
        f"Thank you for taking part in {meeting_title}."
        if pack.attended
        else f"Here is a concise catch-up from {meeting_title}."
    )
    lines = [greeting, "", opening]
    if pack.overview:
        lines.extend(["", pack.overview])
    if pack.takeaways:
        lines.extend(["", "Key outcomes:", *[f"- {item}" for item in pack.takeaways]])
    if pack.assigned_actions:
        lines.extend(
            ["", "Your next steps:", *[f"- {item}" for item in pack.assigned_actions]]
        )
    if pack.relevant_decisions:
        lines.extend(
            ["", "Decisions relevant to you:", *[f"- {item}" for item in pack.relevant_decisions]]
        )
    if pack.contributions and pack.attended:
        lines.extend(["", "Your contributions:", *[f"- {item}" for item in pack.contributions]])
    lines.extend(
        ["", "Please reply if anything needs correction.", "", "Best regards,", "MeetMind"]
    )
    body_text = "\n".join(lines)

    preview = f"Meeting notes and follow-up actions for {meeting_title}."
    html_sections = [
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
          style="border-collapse:collapse;margin:0 0 20px 0;">
          <tr>
            <td style="padding:14px 16px;background-color:#f1f5ff;border-left:4px solid #5364c8;
              color:#26345b;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.55;">
              {escape(pack.overview)}
            </td>
          </tr>
        </table>
        """
        if pack.overview
        else ""
    ]

    def section_table(title: str, items: list[str], *, highlight: bool = False) -> str:
        """Render a compact, email-client-safe table section."""

        if not items:
            return ""
        background = "#f4f7ff" if highlight else "#ffffff"
        border = "#dbe3ff" if highlight else "#e5e9f0"
        rows = "".join(
            f"""
            <tr>
              <td width="28" valign="top" style="padding:9px 0 9px 12px;
                border-bottom:1px solid {border};
                color:#5364c8;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;">
                &bull;
              </td>
              <td valign="top" style="padding:9px 12px 9px 4px;border-bottom:1px solid {border};
                background-color:{background};color:#263248;font-family:Arial,Helvetica,sans-serif;
                font-size:15px;line-height:1.5;">
                {escape(item)}
              </td>
            </tr>
            """
            for item in items
        )
        return f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
          style="border-collapse:collapse;margin:0 0 20px 0;background-color:{background};">
          <tr>
            <td colspan="2" style="padding:12px;background-color:#eef1f8;
              border-bottom:1px solid {border};
              color:#263248;font-family:Arial,Helvetica,sans-serif;font-size:16px;line-height:1.4;">
              <strong>{escape(title)}</strong>
            </td>
          </tr>
          {rows}
        </table>
        """

    if pack.overview:
        html_sections.insert(
            0,
            """
            <p style="margin:0 0 8px 0;color:#263248;font-family:Arial,Helvetica,sans-serif;
              font-size:16px;line-height:1.4;"><strong>Meeting summary</strong></p>
            """,
        )
    html_sections.extend(
        [
            section_table("Key outcomes", pack.takeaways),
            section_table("Your next steps", pack.assigned_actions, highlight=True),
            section_table("Decisions relevant to you", pack.relevant_decisions),
            section_table(
                "Your contributions",
                pack.contributions if pack.attended else [],
            ),
        ]
    )
    html_body = "".join(html_sections)
    body_html = f"""
    <div style="display:none!important;visibility:hidden;opacity:0;color:transparent;
      height:0;width:0;
      overflow:hidden;mso-hide:all;">{escape(preview)}</div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
      style="border-collapse:collapse;background-color:#f3f5f9;margin:0;padding:24px 0;">
      <tr>
        <td align="center" style="padding:24px 12px;">
          <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"
            style="width:100%;max-width:600px;border-collapse:collapse;background-color:#ffffff;
              border:1px solid #e1e5ed;">
            <tr>
              <td style="padding:20px 28px;background-color:#26345b;color:#ffffff;
                font-family:Arial,Helvetica,sans-serif;">
                <div style="font-size:12px;letter-spacing:1px;line-height:1.4;">
                  MEETING FOLLOW-UP
                </div>
                <div style="padding-top:5px;font-size:20px;font-weight:bold;line-height:1.35;">
                  {escape(meeting_title)}
                </div>
              </td>
            </tr>
            <tr>
              <td style="padding:24px 28px 8px;color:#263248;
                font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.6;">
                <p style="margin:0 0 12px 0;">{escape(greeting)}</p>
                <p style="margin:0 0 20px 0;">{escape(opening)}</p>
                {html_body}
                <p style="margin:0 0 18px 0;">Please reply if anything needs correction.</p>
                <p style="margin:0 0 16px 0;">Best regards,<br><strong>MeetMind</strong></p>
              </td>
            </tr>
            <tr>
              <td style="padding:14px 28px;border-top:1px solid #e5e9f0;color:#697386;
                font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.5;">
                Prepared from the meeting notes for your review.
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
    """
    subject = f"{'Meeting catch-up' if not pack.attended else 'Meeting follow-up'}: {meeting_title}"
    return EmailDraft(
        meeting_id=pack.meeting_id,
        person_id=pack.person_id,
        recipient=pack.person_email,
        kind=kind,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
    )
