const form = document.getElementById('uploadForm');
const input = document.getElementById('pdfInput');
const fileSummary = document.getElementById('fileSummary');
const progressPanel = document.getElementById('progressPanel');
const resultPanel = document.getElementById('resultPanel');
const progressText = document.getElementById('progressText');
const progressBar = document.getElementById('progressBar');
const statusText = document.getElementById('statusText');
const resultBody = document.getElementById('resultBody');
const downloadLinks = {
  CPT: document.getElementById('downloadCPT'),
  OP: document.getElementById('downloadOP'),
  GP: document.getElementById('downloadGP'),
};

let currentJobId = null;
let pollTimer = null;

input.addEventListener('change', () => {
  const count = input.files.length;
  if (!count) {
    fileSummary.textContent = 'Chưa có file nào được chọn';
    return;
  }
  const names = Array.from(input.files).slice(0, 3).map((file) => file.name).join(', ');
  fileSummary.textContent = `${count} PDF đã chọn${count > 0 ? ` · ${names}${count > 3 ? '...' : ''}` : ''}`;
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!input.files.length) {
    alert('Vui lòng chọn PDF');
    return;
  }
  if (input.files.length > 100) {
    alert('Chỉ nhận tối đa 100 PDF mỗi lượt');
    return;
  }

  const formData = new FormData();
  Array.from(input.files).forEach((file) => formData.append('files', file));

  progressPanel.hidden = false;
  resultPanel.hidden = true;
  progressBar.style.width = '0%';
  progressText.textContent = `0/${input.files.length}`;
  statusText.textContent = 'Đang gửi file lên máy chủ';
  resultBody.innerHTML = '';
  resetDownloads();

  try {
    const res = await fetch('/api/jobs', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Không thể tạo tác vụ');
    currentJobId = data.job_id;
    startPolling();
  } catch (error) {
    statusText.textContent = error.message;
  }
});

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(fetchStatus, 1200);
  fetchStatus();
}

async function fetchStatus() {
  if (!currentJobId) return;
  try {
    const res = await fetch(`/api/jobs/${currentJobId}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Không thể đọc trạng thái');

    const total = data.total || 1;
    const percent = Math.round((data.progress / total) * 100);
    progressText.textContent = `${data.progress}/${data.total}`;
    progressBar.style.width = `${percent}%`;
    statusText.textContent = data.message;

    if (data.status === 'done') {
      clearInterval(pollTimer);
      renderResults(data);
      resultPanel.hidden = false;
    }
  } catch (error) {
    clearInterval(pollTimer);
    statusText.textContent = error.message;
  }
}

function renderResults(data) {
  resultBody.innerHTML = '';
  data.files.forEach((file) => {
    const row = document.createElement('tr');
    const status = file.error ? `<span class="tag bad">${file.error}</span>` : '<span class="tag ok">Hoàn tất</span>';
    row.innerHTML = `
      <td>${escapeHtml(file.original_name)}</td>
      <td>${escapeHtml(file.asn_no || '-')}</td>
      <td>${escapeHtml(file.eta || '-')}</td>
      <td>${escapeHtml(file.category || '-')}</td>
      <td>${status}</td>
    `;
    resultBody.appendChild(row);
  });

  Object.entries(downloadLinks).forEach(([group, element]) => {
    const href = data.downloads[group];
    if (href) {
      element.href = href;
      element.textContent = `Tải ZIP ${group}`;
      element.classList.remove('disabled');
      element.removeAttribute('aria-disabled');
    }
  });
}

function resetDownloads() {
  Object.entries(downloadLinks).forEach(([group, element]) => {
    element.removeAttribute('href');
    element.textContent = 'Chưa có file ZIP';
    element.classList.add('disabled');
    element.setAttribute('aria-disabled', 'true');
  });
}

function escapeHtml(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}
