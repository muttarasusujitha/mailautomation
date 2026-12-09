"""Reschedule Slot Priority Logic.

Main Priority: CLIENT
Rule: Ask whoever didn't attend first, but if both or unclear, always ask CLIENT.
"""
import logging
from typing import Dict, Any, Literal

logger = logging.getLogger(__name__)

# Type for who should provide slots
SlotProvider = Literal["client", "trainer"]


def determine_slot_provider(
    no_show_missing_role: str | None,
    client_joined: bool | None = None,
    trainer_joined: bool | None = None
) -> SlotProvider:
    """Determine who should provide reschedule slots first.
    
    Priority Rules:
    1. If only CLIENT was missing → Ask CLIENT
    2. If only TRAINER was missing → Ask TRAINER  
    3. If BOTH missing or UNCLEAR → Ask CLIENT (main priority)
    
    Args:
        no_show_missing_role: "client", "trainer", "both", or None
        client_joined: Whether client joined (optional, for validation)
        trainer_joined: Whether trainer joined (optional, for validation)
        
    Returns:
        "client" or "trainer" - who should provide slots first
    """
    # Clean the role value
    role = str(no_show_missing_role or "").strip().lower()
    
    # Rule 1: Only client was missing → Ask CLIENT
    if role == "client":
        logger.info("Client was missing → Asking CLIENT for slots")
        return "client"
    
    # Rule 2: Only trainer was missing → Ask TRAINER
    elif role == "trainer":
        logger.info("Trainer was missing → Asking TRAINER for slots")
        return "trainer"
    
    # Rule 3: Both missing, unclear, or any other case → Ask CLIENT (main priority)
    else:
        logger.info(f"Both/unclear/unknown (role={role}) → Asking CLIENT (main priority)")
        return "client"


def get_reschedule_email_recipients(
    slot_provider: SlotProvider,
    client_email: str,
    trainer_email: str,
    client_name: str = "Client",
    trainer_name: str = "Trainer"
) -> Dict[str, Any]:
    """Get the email recipients for reschedule flow.
    
    Args:
        slot_provider: Who should provide slots ("client" or "trainer")
        client_email: Client email address
        trainer_email: Trainer email address
        client_name: Client name
        trainer_name: Trainer name
        
    Returns:
        Dict with:
        - first_ask: Who to ask for slots first
        - then_confirm: Who to send slots to for confirmation
    """
    if slot_provider == "client":
        return {
            "first_ask": {
                "role": "client",
                "email": client_email,
                "name": client_name,
                "action": "provide_slots",
                "message_type": "request_slots_from_client"
            },
            "then_confirm": {
                "role": "trainer",
                "email": trainer_email,
                "name": trainer_name,
                "action": "confirm_slot",
                "message_type": "confirm_slot_with_trainer"
            }
        }
    else:  # trainer
        return {
            "first_ask": {
                "role": "trainer",
                "email": trainer_email,
                "name": trainer_name,
                "action": "provide_slots",
                "message_type": "request_slots_from_trainer"
            },
            "then_confirm": {
                "role": "client",
                "email": client_email,
                "name": client_name,
                "action": "confirm_slot",
                "message_type": "confirm_slot_with_client"
            }
        }


def build_slot_request_email(
    provider_role: SlotProvider,
    provider_name: str,
    technology: str,
    original_meeting_time: str = "",
    reason: str = "did not attend"
) -> Dict[str, str]:
    """Build email to request slots from the missing party.
    
    Args:
        provider_role: "client" or "trainer"
        provider_name: Name of the person
        technology: Technology/training topic
        original_meeting_time: When the missed meeting was
        reason: Why reschedule is needed
        
    Returns:
        Dict with subject and body
    """
    subject = f"Reschedule Request - Please Share Your Availability - {technology}"
    
    body = f"""Dear {provider_name},

Thank you for confirming you would like to reschedule the {technology} interview.

Since you {reason} the original meeting{f' scheduled for {original_meeting_time}' if original_meeting_time else ''}, please share THREE time slots when you are comfortably available for the interview.

Please reply with your availability in this format:

Slot 1: [Day, Date, Time, Timezone]
Slot 2: [Day, Date, Time, Timezone]
Slot 3: [Day, Date, Time, Timezone]

Example:
Slot 1: Monday, December 9, 10:00 AM IST
Slot 2: Tuesday, December 10, 2:00 PM IST
Slot 3: Wednesday, December 11, 11:00 AM IST

Once we receive your availability, we will confirm with the {'trainer' if provider_role == 'client' else 'client'} and send you the revised meeting invitation.

Regards,
Clahan Technologies"""
    
    return {"subject": subject, "body": body}


def build_slot_confirmation_email(
    confirmer_name: str,
    provider_role: SlotProvider,
    provider_name: str,
    technology: str,
    slots: list[str]
) -> Dict[str, str]:
    """Build email to confirm slots with the other party.
    
    Args:
        confirmer_name: Name of person confirming
        provider_role: Who provided the slots ("client" or "trainer")
        provider_name: Name of person who provided slots
        technology: Technology/training topic
        slots: List of slot strings
        
    Returns:
        Dict with subject and body
    """
    subject = f"Interview Reschedule - Slot Confirmation Needed - {technology}"
    
    slots_text = "\n".join(f"{i+1}. {slot}" for i, slot in enumerate(slots))
    
    body = f"""Dear {confirmer_name},

The {provider_role} ({provider_name}) was unable to attend the original {technology} interview and has requested to reschedule.

They have shared the following available time slots:

{slots_text}

Please let us know which slot works best for you by replying with the slot number (1, 2, or 3).

If none of these slots are suitable for you, please let us know and we will coordinate alternative times.

Regards,
Clahan Technologies"""
    
    return {"subject": subject, "body": body}


# Example usage and test cases
if __name__ == "__main__":
    print("=" * 60)
    print("RESCHEDULE SLOT PRIORITY LOGIC - TEST CASES")
    print("=" * 60)
    
    test_cases = [
        {
            "scenario": "Client didn't join",
            "no_show_missing_role": "client",
            "expected": "client"
        },
        {
            "scenario": "Trainer didn't join",
            "no_show_missing_role": "trainer",
            "expected": "trainer"
        },
        {
            "scenario": "Both didn't join",
            "no_show_missing_role": "both",
            "expected": "client"  # CLIENT IS MAIN PRIORITY
        },
        {
            "scenario": "Unclear/unknown",
            "no_show_missing_role": None,
            "expected": "client"  # CLIENT IS MAIN PRIORITY
        },
        {
            "scenario": "Invalid value",
            "no_show_missing_role": "unknown",
            "expected": "client"  # CLIENT IS MAIN PRIORITY
        }
    ]
    
    for test in test_cases:
        result = determine_slot_provider(test["no_show_missing_role"])
        status = "✅ PASS" if result == test["expected"] else "❌ FAIL"
        print(f"\n{status} - {test['scenario']}")
        print(f"   Input: no_show_missing_role = {test['no_show_missing_role']}")
        print(f"   Expected: {test['expected']}")
        print(f"   Got: {result}")
    
    print("\n" + "=" * 60)
    print("PRIORITY RULE: CLIENT IS MAIN PRIORITY")
    print("- Client missing → Ask CLIENT")
    print("- Trainer missing → Ask TRAINER")
    print("- Both/Unclear → Ask CLIENT (main priority)")
    print("=" * 60)
