() => {
  const out = [];
  document.querySelectorAll('[data-tt="components_RowLayout_FlexRow"]').forEach(row => {
    const a = row.querySelector('a[href*="/video/"]');
    if (!a) return;
    const m = a.href.match(/\/video\/(\d+)/);
    if (!m) return;
    const q = (sel) => { const e = row.querySelector(sel); return e ? e.innerText.trim() : ''; };
    const nums = [...row.querySelectorAll('[data-tt="components_ItemRow_TUXText"]')].map(e => e.innerText.trim());
    const lines = row.innerText.split(String.fromCharCode(10)).map(s => s.trim()).filter(Boolean);
    const fullText = row.innerText || '';
    let violation = '';
    const violMatch = fullText.match(/(Not eligible for the For You feed|Unoriginal|Low-quality|Under review|Content may be restricted|Muted|Removed|Community Guidelines|Không đủ điều kiện|Không nguyên bản|Chất lượng thấp|Đang xét duyệt|Bị tắt tiếng|Bị hạn chế)[^\n]*/i);
    if (violMatch) violation = violMatch[0].trim();
    const codeMatch = fullText.match(/(?:Code|Mã)[:\s#]*([A-Z0-9_-]{3,16})/i);
    out.push({
      id: m[1], url: a.href,
      title: q('[data-tt="components_PostInfoCell_TruncateText"]') || a.innerText.trim(),
      duration: q('[data-tt="VideoCover_index_TUXText"]'),
      stage: q('[data-tt="components_PublishStageLabel_TUXText"]'),
      privacy: q('[data-tt="components_PrivacyCell_TUXButton"]'),
      violation,
      penalty_code: codeMatch ? codeMatch[1] : '',
      nums, lines
    });
  });
  return out;
}
