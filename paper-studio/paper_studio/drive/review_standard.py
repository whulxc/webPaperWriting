"""Human review defaults shared by new workspaces, live gateways and delivery tools."""
from __future__ import annotations


def describe(cfg=None):
    cfg = cfg or {}
    folder = cfg.get("review_drive_folder_id") or (cfg.get("drive_desktop") or {}).get("project_folder_id")
    policy = {
        "schema": "paper-studio.review-delivery.v1",
        "primary": "google_drive_preview",
        "heading": "Google Drive 在线审阅",
        "link_template": "https://drive.google.com/file/d/FILE_ID/view?usp=drivesdk",
        "formats": {
            "manuscript_or_supplement": {"preview": "PDF", "source": "TeX"},
            "highlighted_revision": {"preview": "PDF", "source": "marked editable manuscript"},
            "proposal_report_or_acceptance": {"preview": "PDF"},
            "slides": {"preview": "PDF", "source": "PPTX"},
            "word": {"preview": "PDF", "source": "DOCX"},
            "figure": {"preview": "high-resolution PNG", "source": "SVG or vector PDF"},
            "experiment": {"preview": "PDF report", "separate": "data and code package when requested and permitted"},
        },
        "verification": ["upload completed or existing uploaded version matched",
                         "Drive file ID, MIME type, content identity and intended project folder verified",
                         "current access verified using existing permissions"],
        "sharing": "preserve_existing_permissions",
        "fallback": {"when": ["drive_upload_failed", "drive_unavailable", "user_cannot_preview"],
                     "destinations": ["actual_chat_attachment", "existing_sandbox_download"],
                     "requires": "The current host permits this transfer and can deliver the actual file."},
        "labels": {"zh": "中文审阅版 PDF", "en": "英文审阅版 PDF", "redline": "高亮修订对照版 PDF",
                   "figure": "高清图件 PNG", "slides": "汇报审阅版 PDF", "report": "审查报告 PDF"},
        "editable_sources": "additional links after review files",
        "agent_guidance": (
            "交付供用户审阅的成果时，论文、补充材料、高亮稿、科研方案、实验报告和汇报材料优先生成 PDF，"
            "单独图件用高清 PNG。上传到本工程 Google Drive 后核对真实文件 ID、文件身份、所在目录与现有访问权限，"
            "在“Google Drive 在线审阅”下按本次实际版本给出 https://drive.google.com/file/d/FILE_ID/view?usp=drivesdk。"
            "TeX、DOCX、PPTX、矢量图及需要交付的数据和代码另列。保留现有共享设置。"
            "Drive 上传失败、连接不可用或用户无法预览时，使用当前宿主可实际交付的 Chat 附件或沙盒链接。"),
    }
    if folder:
        policy["project_folder_id"] = folder
    return policy


def review_markdown(receipt, *, kind="auto", language="shared", mime="application/pdf"):
    """Present only verified uploads. The underlying operation owns Drive readback."""
    from paper_studio.drive.preview_link import file_url
    from paper_studio.security.policy import fail
    if (receipt.get("metadata_verified") is not True or receipt.get("access_verified") is not True
            or receipt.get("cloud_verified") is False):
        fail("DRIVE_REVIEW_UNVERIFIED", "The review copy is awaiting Drive verification")
    link = file_url(receipt.get("file_id"))
    if receipt.get("url") != link:
        fail("DRIVE_REVIEW_UNVERIFIED", "The delivery receipt has no verified canonical preview URL")
    policy = describe()
    labels = policy["labels"]
    if mime == "image/png":
        label = labels["figure"]
    elif kind in {"redline", "slides", "report", "experiment"}:
        label = labels["report" if kind == "experiment" else kind]
    else:
        label = labels.get(language, "审阅版 PDF")
    return policy["heading"] + "\n\n[" + label + "](" + link + ")"
