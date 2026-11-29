// Tempelkan kode ini di Google Sheet: Extensions -> Apps Script
// Lalu klik Deploy -> New deployment -> Web app (Execute as: Me, Who has access: Anyone)
// Salin Web App URL-nya ke .env sebagai GOOGLE_SHEET_WEBHOOK_URL

function doPost(e) {
  var data = JSON.parse(e.postData.contents);
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getSheetByName(data.sheet_name || "link_shoope");
  if (!sheet) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: "Sheet not found" }))
      .setMimeType(ContentService.MimeType.JSON);
  }

  var values = sheet.getDataRange().getValues();
  var headers = values[0].map(function (h) { return String(h).trim().toLowerCase(); });
  var urlCol = headers.indexOf("url");
  var tagCol = headers.indexOf("tag");
  var countCol = headers.indexOf("post_count");
  var statusCol = headers.indexOf("status_product");
  var idCol = headers.indexOf("id");
  var topicCol = headers.indexOf("topic_tag");

  if (urlCol === -1) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: "Column 'url' not found" }))
      .setMimeType(ContentService.MimeType.JSON);
  }

  for (var i = 1; i < values.length; i++) {
    if (String(values[i][urlCol]).trim() === String(data.url).trim()) {
      if (tagCol !== -1 && data.tag !== undefined && data.tag !== null) {
        sheet.getRange(i + 1, tagCol + 1).setValue(data.tag);
      }
      if (countCol !== -1 && data.post_count !== undefined && data.post_count !== null) {
        sheet.getRange(i + 1, countCol + 1).setValue(data.post_count);
      }
      if (statusCol !== -1 && data.status_product !== undefined && data.status_product !== null) {
        sheet.getRange(i + 1, statusCol + 1).setValue(data.status_product);
      }
      if (idCol !== -1 && data.id !== undefined && data.id !== null) {
        sheet.getRange(i + 1, idCol + 1).setValue(data.id);
      }
      if (topicCol !== -1 && data.topic_tag !== undefined && data.topic_tag !== null) {
        sheet.getRange(i + 1, topicCol + 1).setValue(data.topic_tag);
      }
      return ContentService.createTextOutput(JSON.stringify({ ok: true, row: i + 1 }))
        .setMimeType(ContentService.MimeType.JSON);
    }
  }

  return ContentService.createTextOutput(JSON.stringify({ ok: false, error: "URL not found" }))
    .setMimeType(ContentService.MimeType.JSON);
}
