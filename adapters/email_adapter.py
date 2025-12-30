"""
Email Adapter for OTP and notifications.

Sends OTP and notification emails via SMTP or AWS SES.
"""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional

from config.settings import Settings

import sys
sys.path.insert(0, '..')
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class EmailAdapter:
    """
    Email adapter for sending OTPs and notifications.
    
    Supports SMTP (for dev) and can be extended for AWS SES (production).
    """

    def __init__(self, settings: Settings):
        """Initialize email adapter."""
        self.smtp_host = getattr(settings, 'smtp_host', 'smtp.gmail.com')
        self.smtp_port = getattr(settings, 'smtp_port', 587)
        self.smtp_user = getattr(settings, 'smtp_user', None)
        self.smtp_password = getattr(settings, 'smtp_password', None)
        self.from_email = getattr(settings, 'from_email', 'noreply@ominsights.in')
        self.from_name = getattr(settings, 'from_name', 'OmInsights')
        self._settings = settings

    async def send_otp(
        self,
        email: str,
        otp: str,
        user_name: str = "User",
    ) -> bool:
        """
        Send OTP via email.
        
        Args:
            email: Recipient email address
            otp: The OTP to send
            user_name: User's name for personalization
            
        Returns:
            True if email was sent successfully
        """
        subject = f"Your OmInsights Verification Code: {otp}"
        
        html_body = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
                .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                .header {{ background: #4F46E5; color: white; padding: 20px; text-align: center; border-radius: 8px 8px 0 0; }}
                .content {{ background: #f9fafb; padding: 30px; border-radius: 0 0 8px 8px; }}
                .otp-box {{ background: white; border: 2px dashed #4F46E5; padding: 20px; text-align: center; margin: 20px 0; border-radius: 8px; }}
                .otp-code {{ font-size: 32px; font-weight: bold; color: #4F46E5; letter-spacing: 8px; }}
                .footer {{ text-align: center; margin-top: 20px; color: #666; font-size: 12px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>🔐 OmInsights Verification</h1>
                </div>
                <div class="content">
                    <p>Hi {user_name},</p>
                    <p>Your verification code for OmInsights registration is:</p>
                    <div class="otp-box">
                        <div class="otp-code">{otp}</div>
                    </div>
                    <p><strong>This code expires in 10 minutes.</strong></p>
                    <p>If you didn't request this code, please ignore this email.</p>
                    <p>Best regards,<br>The OmInsights Team</p>
                </div>
                <div class="footer">
                    <p>© 2025 OmInsights. All rights reserved.</p>
                    <p>Do not share this code with anyone.</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        text_body = f"""
        OmInsights Verification Code
        
        Hi {user_name},
        
        Your verification code is: {otp}
        
        This code expires in 10 minutes.
        
        If you didn't request this code, please ignore this email.
        
        Best regards,
        The OmInsights Team
        """
        
        return await self._send_email(email, subject, html_body, text_body)

    async def send_welcome_email(
        self,
        email: str,
        user_name: str,
    ) -> bool:
        """Send welcome email after successful verification."""
        subject = "Welcome to OmInsights! 🎉"
        
        html_body = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
                .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                .header {{ background: #4F46E5; color: white; padding: 20px; text-align: center; border-radius: 8px 8px 0 0; }}
                .content {{ background: #f9fafb; padding: 30px; border-radius: 0 0 8px 8px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>🎉 Welcome to OmInsights!</h1>
                </div>
                <div class="content">
                    <p>Hi {user_name},</p>
                    <p>Your account has been verified successfully!</p>
                    <p>You can now:</p>
                    <ul>
                        <li>Register your business</li>
                        <li>Set up your AI assistant</li>
                        <li>Start serving customers 24/7</li>
                    </ul>
                    <p>Best regards,<br>The OmInsights Team</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        text_body = f"""
        Welcome to OmInsights!
        
        Hi {user_name},
        
        Your account has been verified successfully!
        
        You can now register your business and start serving customers 24/7.
        
        Best regards,
        The OmInsights Team
        """
        
        return await self._send_email(email, subject, html_body, text_body)

    async def _send_email(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
    ) -> bool:
        """
        Send email via SMTP.
        
        In production, this can be replaced with AWS SES.
        """
        # If SMTP not configured, log and return success (dev mode)
        if not self.smtp_user or not self.smtp_password:
            logger.warning(
                "SMTP not configured - email would be sent",
                to=to_email,
                subject=subject,
            )
            # Return True in dev mode so registration continues
            return True
        
        try:
            msg = MIMEMultipart('alternative')
            msg['Subject'] = subject
            msg['From'] = f"{self.from_name} <{self.from_email}>"
            msg['To'] = to_email
            
            # Attach both plain text and HTML versions
            msg.attach(MIMEText(text_body, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            
            # Send via SMTP
            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                server.starttls()
                server.login(self.smtp_user, self.smtp_password)
                server.sendmail(self.from_email, to_email, msg.as_string())
            
            logger.info("Email sent successfully", to=to_email, subject=subject)
            return True
            
        except Exception as e:
            logger.error("Failed to send email", to=to_email, error=str(e))
            return False
