"""
Gupshup Adapter for WhatsApp OTP.

Sends OTP messages via Gupshup WhatsApp Business API.
"""

from typing import Optional

import httpx

from config.settings import Settings

# Use shared_layer logging
import sys

sys.path.insert(0, '..')
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class GupshupAdapter:
    """
    Gupshup WhatsApp API adapter.
    
    Used to send OTP messages during business verification.
    """

    def __init__(self, settings: Settings):
        """Initialize Gupshup adapter."""
        self.api_key = settings.gupshup_api_key
        self.app_name = settings.gupshup_app_name
        self.source_number = settings.gupshup_source_number  # WhatsApp number registered with Gupshup
        self.base_url = settings.gupshup_base_url

        # HTTP client with timeout
        self._client = httpx.Client(timeout=30.0,
            headers={"apikey": self.api_key, "Content-Type": "application/x-www-form-urlencoded", }, )

    async def send_otp(self, phone_number: str, otp: str, business_name: str, ) -> bool:
        """
        Send OTP via WhatsApp.
        
        Args:
            phone_number: Recipient phone number (with country code)
            otp: The OTP to send
            business_name: Name of the business for context
            
        Returns:
            True if message was sent successfully
        """
        # Check if source number is configured
        if not self.source_number:
            logger.error("GUPSHUP_SOURCE_NUMBER not configured - cannot send OTP")
            return False
            
        try:
            # Format message
            message = (f"🔐 *OmInsights Verification*\n\n"
                       f"Your OTP for *{business_name}* registration is:\n\n"
                       f"*{otp}*\n\n"
                       f"This code expires in 10 minutes.\n"
                       f"Do not share this code with anyone.")

            # Gupshup API payload - use source_number (the registered WhatsApp number)
            payload = {
                "channel": "whatsapp",
                "source": self.source_number,  # WhatsApp number registered with Gupshup
                "destination": phone_number.replace("+", ""),  # Remove + for Gupshup
                "message": message,
                "src.name": self.app_name,
            }

            # Send message
            async with httpx.AsyncClient(timeout=30.0, headers={"apikey": self.api_key,
                "Content-Type": "application/x-www-form-urlencoded", }, ) as client:
                response = await client.post(f"{self.base_url}/msg", data=payload, )

            if response.status_code == 200:
                result = response.json()
                if result.get("status") == "submitted":
                    logger.info(f"OTP sent successfully to {phone_number}")
                    return True
                else:
                    logger.warning(f"OTP send returned non-success: {result}")
                    return False
            else:
                logger.error(f"OTP send failed: {response.status_code} - {response.text}")
                return False

        except Exception as e:
            logger.error(f"Failed to send OTP: {e}")
            return False

    async def send_welcome_message(self, phone_number: str, business_name: str, ) -> bool:
        """
        Send welcome message after successful verification.
        
        Args:
            phone_number: Business WhatsApp number
            business_name: Name of the business
            
        Returns:
            True if message was sent successfully
        """
        # Check if source number is configured
        if not self.source_number:
            logger.warning("GUPSHUP_SOURCE_NUMBER not configured - skipping welcome message")
            return False
            
        try:
            message = (f"🎉 *Welcome to OmInsights!*\n\n"
                       f"*{business_name}* is now verified and ready to go live.\n\n"
                       f"Your AI assistant will help answer customer questions "
                       f"24/7 using your verified business information.\n\n"
                       f"Next steps:\n"
                       f"1. Review your business profile\n"
                       f"2. Add your menu/services\n"
                       f"3. Go live!\n\n"
                       f"Need help? Reply to this message.")

            async with httpx.AsyncClient(timeout=30.0, headers={"apikey": self.api_key,
                "Content-Type": "application/x-www-form-urlencoded", }, ) as client:
                response = await client.post(f"{self.base_url}/msg",
                    data={
                        "channel": "whatsapp",
                        "source": self.source_number,
                        "destination": phone_number.replace("+", ""),
                        "message": message,
                        "src.name": self.app_name,
                    }, )

            return response.status_code == 200

        except Exception as e:
            logger.error(f"Failed to send welcome message: {e}")
            return False

    def close(self) -> None:
        """Close the HTTP client."""
        self._client.close()
