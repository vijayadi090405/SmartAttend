const KIOSK_ID = "KIOSK_01";
const B = import.meta.env.VITE_API_BASE || "http://localhost:8000/api";

async function r(path, options = {}) {
  const token = localStorage.sa_token;
  const response = await fetch(B + path, {
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(data.error || "Request failed");
  return data;
}

async function download(path) {
  const token = localStorage.sa_token;
  const response = await fetch(B + path, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw Error(data.error || "Download failed");
  }
  return response.blob();
}

const query = (params = {}) => {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "" && v !== "ALL") q.set(k, v);
  });
  const s = q.toString();
  return s ? `?${s}` : "";
};

export const api = {
  login: x => r("/auth/login", { method: "POST", body: JSON.stringify(x) }),
  logout: () => r("/auth/logout", { method: "POST" }),
  summary: () => r("/dashboard/summary"),
  settings: () => r("/settings"),
  saveSettings: x => r("/settings", { method: "POST", body: JSON.stringify(x) }),

  batches: () => r("/batches"),
  addBatch: x => r("/batches", { method: "POST", body: JSON.stringify(x) }),
  updateBatch: (i, x) => r(`/batches/${i}`, { method: "PUT", body: JSON.stringify(x) }),
  removeBatch: i => r(`/batches/${i}`, { method: "DELETE" }),
  batchStudents: i => r(`/batches/${i}/students`),

  students: () => r("/students"),
  student: i => r(`/students/${i}`),
  addStudent: x => r("/students", { method: "POST", body: JSON.stringify(x) }),
  updateStudent: (i, x) => r(`/students/${i}`, { method: "PUT", body: JSON.stringify(x) }),
  removeStudent: i => r(`/students/${i}`, { method: "DELETE" }),
  studentAttendance: (i, months = 15) => r(`/students/${i}/attendance?months=${months}`),

  fingerprintEnroll: (i, x) => r(`/students/${i}/fingerprint/enroll`, { method: "POST", body: JSON.stringify(x) }),
  fingerprintEnrollmentStatus: id => r(`/fingerprint/enrollment/status/${id}`),
  fingerprintDeleteStatus: id => r(`/fingerprint/delete/status/${id}`),
  fingerprintWipe: () => r("/fingerprint/wipe", { method: "POST" }),
  fingerprintWipeStatus: id => r(`/fingerprint/wipe/status/${id}`),
  faceEnroll: (i, image) => r(`/students/${i}/face/enroll`, { method: "POST", body: JSON.stringify({ image }) }),
  removeFace: i => r(`/students/${i}/face`, { method: "DELETE" }),
  faceImage: i => r(`/face/${i}`),
  faceVerify: image => r("/face/verify", { method: "POST", body: JSON.stringify({ image }) }),
  faceAttendanceCapture: (image, deviceId = "KIOSK_01") => r(`/face/attendance/capture?device_id=${encodeURIComponent(deviceId)}`, { method: "POST", body: JSON.stringify({ image }) }),
  kioskFaceAttendanceCapture: (image, deviceId = "KIOSK_01") => r("/kiosk/face/attendance/capture", { method: "POST", body: JSON.stringify({ image, device_id: deviceId }) }),
  attendanceDetails: id => r(`/attendance/${id}/details`),
  fingerprintTest: x => r("/fingerprint/verification/test", { method: "POST", body: JSON.stringify(x || {}) }),
  fingerprintLatest: since => r(`/fingerprint/verification/latest${since ? `?since=${encodeURIComponent(since)}` : ""}`),

  attendance: params => r(`/attendance${query(params)}`),
  attendanceDashboard: params => r(`/attendance/dashboard${query(params)}`),
  classAttendance: (id, date) => r(`/attendance/class/${id}${query({ date })}`),
  record: x => r("/attendance/record", { method: "POST", body: JSON.stringify(x) }),
  logs: () => r("/logs"),

  timetable: batchId => r(`/timetable${query({ batch_id: batchId })}`),
  addTimetable: x => r("/timetable", { method: "POST", body: JSON.stringify(x) }),
  updateTimetable: (i, x) => r(`/timetable/${i}`, { method: "PUT", body: JSON.stringify(x) }),
  removeTimetable: i => r(`/timetable/${i}`, { method: "DELETE" }),

  devices: () => r("/devices"),
  kioskState: () => r(`/devices/${KIOSK_ID}/state`),
  kioskAdminOpen: () => r(`/devices/${KIOSK_ID}/admin/open`, { method: "POST" }),
  kioskAdminHeartbeat: () => r(`/devices/${KIOSK_ID}/admin/heartbeat`, { method: "POST" }),
  kioskAdminClose: () => r(`/devices/${KIOSK_ID}/admin/close`, { method: "POST" }),
  wifi: (id, x) => r(`/devices/${id}/wifi`, { method: "POST", body: JSON.stringify(x) }),

  cleanup: () => r("/maintenance/cleanup", { method: "POST" }),
  notificationTest: () => r("/notifications/test", { method: "POST" }),
  exportAttendance: params => download(`/export/attendance.xlsx${query(params)}`),
};
