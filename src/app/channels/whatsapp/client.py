from typing import Any

import httpx2

from app.shared.schemas import (
    FlowLaunchPayload,
    ListSection,
    ReplyButton,
    TemplatePayload,
)


class WhatsAppAPIError(RuntimeError):
    """Raised when Meta Graph API returns a non-2xx status code."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(f"WhatsApp Graph API error ({status_code}): {body}")
        self.status_code = status_code
        self.body = body


class WhatsAppCloudClient:
    """Async Meta WhatsApp Cloud API client backed by httpx2."""

    def __init__(self, http_client: httpx2.AsyncClient, *, graph_base_url: str) -> None:
        self._http = http_client
        self._base_url = graph_base_url.rstrip("/")

    async def _post_message(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        payload: dict[str, Any],
    ) -> str | None:
        url = f"{self._base_url}/{phone_number_id}/messages"
        response = await self._http.post(
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        if response.status_code >= 400:
            raise WhatsAppAPIError(response.status_code, response.text)
        data = response.json()
        messages = data.get("messages")
        if isinstance(messages, list) and messages:
            first_id = messages[0].get("id")
            return str(first_id) if first_id is not None else None
        return None

    async def send_text(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        body: str,
        preview_url: bool = False,
    ) -> str | None:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"preview_url": preview_url, "body": body},
        }
        return await self._post_message(
            phone_number_id=phone_number_id,
            access_token=access_token,
            payload=payload,
        )

    async def send_reply_buttons(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        body: str,
        buttons: list[ReplyButton],
        header_text: str | None = None,
        footer_text: str | None = None,
    ) -> str | None:
        interactive: dict[str, Any] = {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": btn.id, "title": btn.title}}
                    for btn in buttons
                ]
            },
        }
        if header_text:
            interactive["header"] = {"type": "text", "text": header_text}
        if footer_text:
            interactive["footer"] = {"text": footer_text}

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": interactive,
        }
        return await self._post_message(
            phone_number_id=phone_number_id,
            access_token=access_token,
            payload=payload,
        )

    async def send_interactive_list(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        body: str,
        button_label: str,
        sections: list[ListSection],
        header_text: str | None = None,
        footer_text: str | None = None,
    ) -> str | None:
        formatted_sections: list[dict[str, Any]] = []
        for section in sections:
            rows: list[dict[str, Any]] = []
            for row in section.rows:
                row_dict: dict[str, Any] = {"id": row.id, "title": row.title}
                if row.description:
                    row_dict["description"] = row.description
                rows.append(row_dict)
            formatted_sections.append({"title": section.title, "rows": rows})

        interactive: dict[str, Any] = {
            "type": "list",
            "body": {"text": body},
            "action": {"button": button_label, "sections": formatted_sections},
        }
        if header_text:
            interactive["header"] = {"type": "text", "text": header_text}
        if footer_text:
            interactive["footer"] = {"text": footer_text}

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": interactive,
        }
        return await self._post_message(
            phone_number_id=phone_number_id,
            access_token=access_token,
            payload=payload,
        )

    async def send_template(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        template: TemplatePayload,
    ) -> str | None:
        components: list[dict[str, Any]] = []
        if template.body_parameters:
            components.append(
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": param} for param in template.body_parameters
                    ],
                }
            )
        for idx, btn_payload in enumerate(template.button_payloads):
            components.append(
                {
                    "type": "button",
                    "sub_type": "quick_reply",
                    "index": str(idx),
                    "parameters": [{"type": "payload", "payload": btn_payload}],
                }
            )

        template_obj: dict[str, Any] = {
            "name": template.name,
            "language": {"code": template.language_code},
        }
        if components:
            template_obj["components"] = components

        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "template",
            "template": template_obj,
        }
        return await self._post_message(
            phone_number_id=phone_number_id,
            access_token=access_token,
            payload=payload,
        )

    async def send_flow(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to: str,
        flow: FlowLaunchPayload,
    ) -> str | None:
        flow_params: dict[str, Any] = {
            "flow_message_version": "3",
            "flow_token": flow.flow_token,
            "flow_id": flow.flow_id,
            "flow_cta": flow.flow_cta,
            "flow_action": "navigate",
            "mode": flow.mode,
        }
        if flow.initial_screen:
            action_payload: dict[str, Any] = {"screen": flow.initial_screen}
            if flow.initial_data:
                action_payload["data"] = flow.initial_data
            flow_params["flow_action_payload"] = action_payload

        interactive: dict[str, Any] = {
            "type": "flow",
            "body": {"text": flow.body_text},
            "action": {"name": "flow", "parameters": flow_params},
        }
        if flow.header_text:
            interactive["header"] = {"type": "text", "text": flow.header_text}
        if flow.footer_text:
            interactive["footer"] = {"text": flow.footer_text}

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": interactive,
        }
        return await self._post_message(
            phone_number_id=phone_number_id,
            access_token=access_token,
            payload=payload,
        )

    async def mark_as_read(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        message_id: str,
    ) -> None:
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        await self._post_message(
            phone_number_id=phone_number_id,
            access_token=access_token,
            payload=payload,
        )

    async def download_media(
        self,
        *,
        access_token: str,
        media_id: str,
    ) -> tuple[bytes, str]:
        """Download binary media via Meta's 2-step Graph API media lookup."""
        headers = {"Authorization": f"Bearer {access_token}"}
        meta_resp = await self._http.get(f"{self._base_url}/{media_id}", headers=headers)
        if meta_resp.status_code >= 400:
            raise WhatsAppAPIError(meta_resp.status_code, meta_resp.text)
        meta_json = meta_resp.json()
        download_url = str(meta_json["url"])
        mime_type = str(meta_json.get("mime_type", "application/octet-stream"))

        media_resp = await self._http.get(download_url, headers=headers)
        if media_resp.status_code >= 400:
            raise WhatsAppAPIError(media_resp.status_code, media_resp.text)
        return media_resp.content, mime_type
