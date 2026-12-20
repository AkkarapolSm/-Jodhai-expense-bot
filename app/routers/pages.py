from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["pages"])


def _layout(title: str, body_html: str) -> HTMLResponse:
    html = f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title} — JodHai</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Tahoma, sans-serif;
      background: #f5f7f9;
      color: #222;
      margin: 0;
      padding: 32px 16px;
      line-height: 1.65;
    }}
    .card {{
      background: #fff;
      max-width: 720px;
      margin: 0 auto;
      border-radius: 16px;
      padding: 32px 28px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.06);
    }}
    h1 {{ color: #1DB446; margin-top: 0; font-size: 26px; }}
    h2 {{ font-size: 18px; margin-top: 24px; }}
    a {{ color: #1DB446; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .footer {{ margin-top: 28px; padding-top: 16px; border-top: 1px solid #eee; font-size: 13px; color: #666; }}
  </style>
</head>
<body>
  <div class="card">
    {body_html}
    <div class="footer">
      <a href="/">หน้าหลัก</a> ·
      <a href="/privacy">นโยบายความเป็นส่วนตัว (Privacy Policy)</a> ·
      <a href="/terms">ข้อตกลงการใช้งาน (Terms of Service)</a>
    </div>
  </div>
</body>
</html>"""
    return HTMLResponse(content=html)


@router.get("/", response_class=HTMLResponse)
def home_page():
    return _layout(
        "JodHai Expense Bot",
        """
        <h1>JodHai — บันทึกรายรับ-รายจ่ายผ่าน LINE</h1>
        <p>
          <strong>JodHai</strong> คือแชทบอท LINE สำหรับบันทึกรายรับ-รายจ่ายส่วนตัวอัตโนมัติ
          โดยอ่านเฉพาะอีเมลแจ้งเตือนการทำรายการจากธนาคาร/แอปชำระเงิน (Read-only)
          และรองรับการจดเองหรือส่งรูปสลิปผ่านแชท LINE
        </p>
        <h2>ความสามารถหลัก</h2>
        <ul>
          <li>เชื่อมต่อ Gmail แบบ Read-only เพื่อดึงอีเมลแจ้งเตือนรายจ่ายอัตโนมัติ</li>
          <li>สรุปยอดรายรับ-รายจ่าย รายวัน / รายสัปดาห์ / รายเดือน</li>
          <li>ตั้งงบประมาณและแจ้งเตือนเมื่อใช้ถึง 80% / 100%</li>
          <li>ส่งรูปสลิปหรือพิมพ์จดรายการเงินสดเองได้</li>
        </ul>
        <p>ติดต่อผู้ดูแล: <a href="mailto:akkarapolsimlee11@gmail.com">akkarapolsimlee11@gmail.com</a></p>
        """,
    )


@router.get("/privacy", response_class=HTMLResponse)
def privacy_page():
    return _layout(
        "Privacy Policy",
        """
        <h1>นโยบายความเป็นส่วนตัว (Privacy Policy)</h1>
        <p><strong>วันที่มีผลบังคับใช้:</strong> 20 ธันวาคม 2026</p>
        <h2>1. ข้อมูลที่เราจัดเก็บ</h2>
        <ul>
          <li>LINE User ID และอีเมลที่ยืนยันผ่าน Google OAuth 2.0</li>
          <li>ข้อมูลรายการทางการเงินที่สกัดจากอีเมลแจ้งเตือนธนาคาร (วันที่, ยอดเงิน, ชื่อร้าน/ผู้รับ, หมวดหมู่, เลขที่อ้างอิง)</li>
          <li>Google OAuth Refresh Token สำหรับดึงอีเมลแจ้งเตือนใหม่ตามสิทธิ์ที่คุณอนุญาต</li>
        </ul>
        <h2>2. การใช้ข้อมูล Google / Gmail API</h2>
        <p>
          JodHai ขอสิทธิ์เข้าถึง Gmail แบบ <strong>อ่านอย่างเดียว (gmail.readonly)</strong>
          เพื่อค้นหาและสกัดข้อมูลจากอีเมลแจ้งเตือนการชำระเงิน/โอนเงินของธนาคารเท่านั้น
          เราไม่ส่ง ลบ หรือแก้ไขอีเมลใดๆ และไม่นำข้อมูลของคุณไปขายหรือเปิดเผยต่อบุคคลภายนอก
        </p>
        <h2>3. การแยกข้อมูลและความปลอดภัย</h2>
        <p>
          ข้อมูลรายการทางการเงินของแต่ละผู้ใช้ถูกแยกออกจากกันด้วย <code>user_id</code> ในฐานข้อมูล
          คุณสามารถลบรายการผ่านแชท LINE หรือเพิกถอนสิทธิ์การเข้าถึงได้ตลอดเวลาที่
          <a href="https://myaccount.google.com/permissions" target="_blank" rel="noopener">Google Account Permissions</a>
        </p>
        <h2>4. ติดต่อเรา</h2>
        <p>หากต้องการลบข้อมูลบัญชีหรือสอบถามเพิ่มเติม ติดต่อ: <a href="mailto:akkarapolsimlee11@gmail.com">akkarapolsimlee11@gmail.com</a></p>
        """,
    )


@router.get("/terms", response_class=HTMLResponse)
def terms_page():
    return _layout(
        "Terms of Service",
        """
        <h1>ข้อตกลงการใช้งาน (Terms of Service)</h1>
        <p><strong>วันที่มีผลบังคับใช้:</strong> 20 ธันวาคม 2026</p>
        <h2>1. ขอบเขตบริการ</h2>
        <p>
          JodHai ให้บริการเครื่องมือช่วยบันทึกรายรับ-รายจ่ายส่วนตัวผ่าน LINE Messaging API
          โดยผู้ใช้เป็นเจ้าของข้อมูลทั้งหมดที่บันทึกในบัญชีของตนเอง
        </p>
        <h2>2. ความถูกต้องของข้อมูล</h2>
        <p>
          ระบบใช้การประมวลผลอัตโนมัติ (Regex และ AI) เพื่อช่วยอ่านอีเมลและสลิป
          ผู้ใช้งานควรตรวจสอบความถูกต้องของยอดเงินและหมวดหมู่ก่อนนำไปใช้ตัดสินใจทางการเงิน
        </p>
        <h2>3. การยกเลิกการใช้งาน</h2>
        <p>
          คุณสามารถหยุดใช้งานและเพิกถอนสิทธิ์การเข้าถึง Gmail ได้ทุกเมื่อผ่านหน้าการตั้งค่าบัญชี Google
        </p>
        <h2>4. ติดต่อเรา</h2>
        <p>ติดต่อผู้ดูแลระบบ: <a href="mailto:akkarapolsimlee11@gmail.com">akkarapolsimlee11@gmail.com</a></p>
        """,
    )
