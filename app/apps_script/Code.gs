// ================= CONFIG =================
const WEBHOOK_URL = "https://b5ba-203-158-140-130.ngrok-free.app/webhook/email";
const WEBHOOK_SECRET = "change-this-secret"; // ต้องตรงกับ WEBHOOK_SHARED_SECRET ในไฟล์ .env
const LABEL_NAME = "Logged";
const PROCESSED_MESSAGE_PREFIX = "processed_message_v3_";
const LAST_CHECKED_AT_KEY = "last_checked_at";
const CHECKPOINT_OVERLAP_MS = 15 * 60 * 1000; // กันอีเมลดีเลย์เข้ากล่องจดหมายหลัง checkpoint เลื่อนไปแล้ว
const PAYMENT_SUBJECT_RE =
  /แจ้งผลการทำรายการ|ชำระเงิน|โอนเงิน|ใบเสร็จ|ตัดเงิน|payment|transfer|receipt|transaction|charged|debited|purchase|order confirmation/i;
const NON_PAYMENT_SUBJECT_RE =
  /newsletter|new season|free draws|monthly build|developer program|policy update|อัปเดตนโยบาย|ยอดเกินกำหนด|overdue|payment due|payment issue|payment failed|payment method|อัปเดตการชำระเงิน|suspended|สิ้นสุด|expired/i;
// ==========================================

function syncPaymentEmails() {
  const properties = PropertiesService.getScriptProperties();
  const checkpointMs = Number(properties.getProperty(LAST_CHECKED_AT_KEY));
  const scanStartedAt = new Date();

  if (!checkpointMs) {
    properties.setProperty(LAST_CHECKED_AT_KEY, String(scanStartedAt.getTime()));
    Logger.log("ตั้งเวลาเริ่มตรวจแล้ว อีเมลเก่าจะไม่ถูกส่ง");
    return;
  }

  // Search with a one-day overlap, then filter messages by the exact checkpoint.
  const searchAfter = new Date(checkpointMs - 24 * 60 * 60 * 1000);
  const query = [
    '{from:kplus@kasikornbank.com subject:"แจ้งผลการทำรายการ" subject:"ชำระเงิน" subject:โอนเงิน subject:ใบเสร็จ subject:ตัดเงิน subject:payment subject:transfer subject:receipt subject:transaction subject:charged subject:debited subject:purchase subject:"order confirmation"}',
    `after:${Utilities.formatDate(searchAfter, "GMT", "yyyy/MM/dd")}`,
    "-category:promotions",
    "-category:social",
    "-category:forums",
  ].join(" ");

  const threadsById = {};
  const pageSize = 100;
  let start = 0;
  while (true) {
    const page = GmailApp.search(query, start, pageSize);
    for (const thread of page) {
      threadsById[thread.getId()] = thread;
    }
    if (page.length < pageSize) {
      break;
    }
    start += page.length;
  }
  const threads = Object.values(threadsById);
  if (threads.length === 0) {
    Logger.log(`ไม่พบอีเมลใหม่หลัง ${new Date(checkpointMs).toISOString()}`);
    properties.setProperty(LAST_CHECKED_AT_KEY, String(scanStartedAt.getTime()));
    return;
  }

  let label = GmailApp.getUserLabelByName(LABEL_NAME);
  if (!label) {
    label = GmailApp.createLabel(LABEL_NAME);
  }

  const userEmail = Session.getActiveUser().getEmail();
  const threadSucceeded = {};
  const messages = [];
  const scanStartedAtMs = scanStartedAt.getTime();
  const effectiveCheckpointMs = checkpointMs - CHECKPOINT_OVERLAP_MS;

  for (const thread of threads) {
    threadSucceeded[thread.getId()] = true;
    for (const msg of thread.getMessages()) {
      const receivedAtMs = msg.getDate().getTime();
      if (receivedAtMs > effectiveCheckpointMs && receivedAtMs <= scanStartedAtMs) {
        messages.push({ thread: thread, message: msg });
      }
    }
  }

  Logger.log(
    `พบ ${threads.length} thread(s), ${messages.length} ข้อความในช่วงหลัง ${new Date(effectiveCheckpointMs).toISOString()}`
  );
  messages.sort((a, b) => a.message.getDate().getTime() - b.message.getDate().getTime());

  const failedThreads = {};
  for (const item of messages) {
    const threadId = item.thread.getId();
    const msg = item.message;
    const messageKey = `${PROCESSED_MESSAGE_PREFIX}${msg.getId()}`;
    if (properties.getProperty(messageKey) || failedThreads[threadId]) {
      continue;
    }

    const subject = msg.getSubject();
    if (!PAYMENT_SUBJECT_RE.test(subject) || NON_PAYMENT_SUBJECT_RE.test(subject)) {
      Logger.log(`ข้ามหัวข้อไม่ตรงเงื่อนไข: ${subject}`);
      properties.setProperty(messageKey, "skipped");
      continue;
    }

    const payload = {
      sender_email: userEmail,
      original_from: msg.getFrom(),
      subject: subject,
      body_text: msg.getPlainBody() || "",
      body_html: msg.getBody() || "",
      received_at: msg.getDate().toISOString(),
    };

    const options = {
      method: "post",
      contentType: "application/json",
      headers: {
        "X-Webhook-Secret": WEBHOOK_SECRET,
        "ngrok-skip-browser-warning": "true",
      },
      payload: JSON.stringify(payload),
      muteHttpExceptions: true,
    };

    try {
      const res = UrlFetchApp.fetch(WEBHOOK_URL, options);
      const code = res.getResponseCode();
      Logger.log(`[${code}] ${subject} -> ${res.getContentText()}`);

      if (code >= 200 && code < 300) {
        properties.setProperty(messageKey, "sent");
      } else {
        threadSucceeded[threadId] = false;
        failedThreads[threadId] = true;
      }
    } catch (err) {
      Logger.log(`Error sending email "${subject}": ${err}`);
      threadSucceeded[threadId] = false;
      failedThreads[threadId] = true;
    }
  }

  for (const thread of threads) {
    if (threadSucceeded[thread.getId()]) {
      thread.addLabel(label);
    } else {
      thread.removeLabel(label);
    }
  }

  if (Object.values(threadSucceeded).every(Boolean)) {
    properties.setProperty(LAST_CHECKED_AT_KEY, String(scanStartedAtMs));
  }
}

function installEmailTrigger() {
  const handler = "syncPaymentEmails";
  const existingTriggers = ScriptApp.getProjectTriggers();

  for (const trigger of existingTriggers) {
    if (trigger.getHandlerFunction() === handler) {
      ScriptApp.deleteTrigger(trigger);
    }
  }

  PropertiesService.getScriptProperties().setProperty(
    LAST_CHECKED_AT_KEY,
    String(new Date().getTime() - 15 * 60 * 1000)
  );
  ScriptApp.newTrigger(handler).timeBased().everyMinutes(1).create();
  Logger.log("ตั้งให้ตรวจอีเมลใหม่ทุก 1 นาที พร้อมตรวจย้อนหลัง 15 นาที");
  syncPaymentEmails();
}
