import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity, AlertCircle, ArrowUp, Bell, CalendarDays, Camera, Check, ChevronDown,
  Download, Eye, Fingerprint, LayoutDashboard, LogOut, Menu,
  Monitor, Moon, Pencil, Plus, RefreshCw, Search, Settings, ShieldCheck,
  Sun, Trash2, Users, Video, Wifi, X, Database, Clock3, FileSpreadsheet, ChevronRight,
} from "lucide-react";
import { api } from "./api";
import "./styles.css";

const BUFFER_OPTIONS = [1, 2, 3, 5, 10, 15, 20, 30];
const RETENTION_OPTIONS = [3, 6, 9, 12, 15];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function Login({ onLogin }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true); setError("");
    try { const x = await api.login({ username, password }); localStorage.sa_token = x.token; onLogin(); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <div className="login"><div className="loginbox">
    <div className="brand"><b>S</b><span><strong>SmartAttend</strong><small>Administration</small></span></div>
    <h1>Sign in</h1><p>Access the SmartAttend administration console.</p>
    <label>Username<input value={username} onChange={e => setUsername(e.target.value)} /></label>
    <label>Password<input type="password" value={password} onChange={e => setPassword(e.target.value)} onKeyDown={e => e.key === "Enter" && submit()} /></label>
    {error && <div className="error"><AlertCircle size={16}/>{error}</div>}
    <button className="primary full" disabled={busy} onClick={submit}>{busy ? "Signing in…" : "Sign in"}</button>
    <small className="muted">Enter the administrator credentials configured for this deployment.</small>
  </div></div>;
}

const parseServerDate = value => {
  if (!value) return null;
  if (value instanceof Date) return value;
  const text = String(value);
  return new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(text) ? text : `${text}Z`);
};
const formatServerDateTime = value => { const d = parseServerDate(value); return d && !Number.isNaN(d.getTime()) ? d.toLocaleString() : "—"; };
const formatServerTime = value => { const d = parseServerDate(value); return d && !Number.isNaN(d.getTime()) ? d.toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}) : "—"; };
const formatClockDate = d => `${String(d.getDate()).padStart(2,"0")}/${String(d.getMonth()+1).padStart(2,"0")}/${d.getFullYear()}`;
const formatClockTime = d => `${String(d.getHours()).padStart(2,"0")}:${String(d.getMinutes()).padStart(2,"0")}:${String(d.getSeconds()).padStart(2,"0")}`;

const nav = [
  ["dashboard", "Dashboard", LayoutDashboard], ["students", "Students", Users],
  ["attendance", "Attendance", CalendarDays], ["timetable", "Timetable", Clock3],
  ["manage", "Manage Data", Database], ["logs", "Verification Logs", Activity],
  ["device", "Device", Monitor], ["settings", "Settings", Settings],
];
const routeFor = id => `/${id}`;
const pageFromPath = () => { const id = window.location.pathname.split("/").filter(Boolean)[0]; return nav.some(x => x[0] === id) ? id : "dashboard"; };
const PASTELS = [
  ["rose", "Rose", "#d98f9b", "#f5dfe3"], ["lavender", "Lavender", "#9b8acb", "#e7e1f5"],
  ["sage", "Sage", "#7da58b", "#dfeee4"], ["sky", "Sky", "#6e9fc4", "#dcecf7"],
  ["peach", "Peach", "#d79a76", "#f6e4d7"], ["butter", "Butter", "#c3a34d", "#f6efcf"],
  ["mint", "Mint", "#69a89a", "#dcefe9"], ["slate", "Slate", "#8794a6", "#e4e8ee"],
];

function App() {
  const [logged, setLogged] = useState(!!localStorage.sa_token);
  if (!logged) return <Login onLogin={() => setLogged(true)} />;
  return <Console logout={() => { api.logout().catch(() => {}); localStorage.removeItem("sa_token"); setLogged(false); }} />;
}

function Console({ logout }) {
  const [page, setPage] = useState(pageFromPath());
  const [dark, setDark] = useState(localStorage.dark !== "false");
  const [palette, setPalette] = useState(localStorage.sa_palette || "lavender");
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [logFocus, setLogFocus] = useState(null);
  const [mobile, setMobile] = useState(false);
  const [globalSearch, setGlobalSearch] = useState("");
  const [clock, setClock] = useState(new Date());
  const [msg, setMsg] = useState("");
  const [load, setLoad] = useState(false);
  const [mode, setMode] = useState("ATTENDANCE");
  const [modeBusy, setModeBusy] = useState(false);
  const [data, setData] = useState({ summary: {}, students: [], attendance: [], logs: [], devices: [], batches: [] });
  const [captureSettings, setCaptureSettings] = useState({ face_capture_source: "PC", fingerprint_capture_source: "KIOSK", attendance_mode: "fingerprint_only" });

  useEffect(() => { const t=setInterval(()=>setClock(new Date()),1000); return ()=>clearInterval(t); }, []);
  useEffect(() => { document.documentElement.dataset.theme = dark ? "dark" : "light"; document.documentElement.dataset.palette = palette; localStorage.dark = dark; localStorage.sa_palette = palette; }, [dark, palette]);
  useEffect(() => { const onPop = () => setPage(pageFromPath()); window.addEventListener("popstate", onPop); return () => window.removeEventListener("popstate", onPop); }, []);
  const go = id => { window.history.pushState({}, "", routeFor(id)); setPage(id); setMobile(false); };

  useEffect(() => {
    let alive = true;
    // A fresh admin session starts with the kiosk in Attendance Mode.
    api.kioskAdminClose().catch(() => {});
    api.kioskState().then(s => alive && setMode(s.mode || "ATTENDANCE")).catch(() => {});
    return () => { alive = false; api.kioskAdminClose().catch(() => {}); };
  }, []);

  useEffect(() => {
    if (mode !== "ADMIN") return undefined;
    const timer = setInterval(() => api.kioskAdminHeartbeat().catch(() => setMode("ATTENDANCE")), 1000);
    return () => clearInterval(timer);
  }, [mode]);

  useEffect(() => {
    const timer = setInterval(async () => {
      try {
        const [devices, state] = await Promise.all([api.devices(), api.kioskState()]);
        setData(prev => ({ ...prev, devices: devices.devices }));
        setMode(state.mode || "ATTENDANCE");
      } catch (_) {}
    }, 5000);
    return () => clearInterval(timer);
  }, []);

  async function toggleMode() {
    setModeBusy(true);
    try {
      if (mode === "ATTENDANCE") { await api.kioskAdminOpen(); setMode("ADMIN"); setMsg("Admin Mode enabled. Enrollment and administrative kiosk operations are now available."); }
      else { await api.kioskAdminClose(); setMode("ATTENDANCE"); setMsg("Attendance Mode enabled. Student attendance scanning is active."); }
    } catch (e) { setMsg(e.message); } finally { setModeBusy(false); }
  }

  async function refresh() {
    setLoad(true);
    try {
      const [summary, students, attendance, logs, devices, batches] = await Promise.all([
        api.summary(), api.students(), api.attendance({}), api.logs(), api.devices(), api.batches(),
      ]);
      setData({ summary: summary.summary, students: students.students, attendance: attendance.attendance, logs: logs.logs, devices: devices.devices, batches: batches.batches });
    } catch (e) { setMsg(e.message); if (/login/i.test(e.message)) logout(); }
    finally { setLoad(false); }
  }
  useEffect(() => { refresh(); api.settings().then(x => setCaptureSettings(x.settings)).catch(() => {}); }, []);

  const filteredStudents = useMemo(() => {
    const q = globalSearch.trim().toLowerCase();
    if (!q) return data.students;
    return data.students.filter(s => [s.name, s.student_code, s.batch, s.phone].join(" ").toLowerCase().includes(q));
  }, [data.students, globalSearch]);

  return <div className="shell">
    <aside className={mobile ? "side open" : "side"}>
      <div className="brand"><b>S</b><span><strong>SmartAttend</strong><small>Administration</small></span></div>
      {nav.map(([id, label, Icon]) => <button key={id} className={page === id ? "nav active" : "nav"} onClick={() => go(id)}><Icon size={18}/>{label}</button>)}
      <button className="nav logout" onClick={logout}><LogOut size={18}/>Sign out</button>
    </aside>
    {mobile && <button className="backdrop" onClick={() => setMobile(false)} />}
    <section className="main">
      <header>
        <button className="icon mobile" onClick={() => setMobile(true)}><Menu/></button>
        <span className="crumb">Administration / <b>{nav.find(x => x[0] === page)?.[1]}</b></span><div className="top-clock"><Clock3 size={15}/><span>{formatClockDate(clock)}</span><b>{formatClockTime(clock)}</b></div>
        <div className="actions">
          <label className="search"><Search size={16}/><input placeholder="Search students…" value={globalSearch} onChange={e => setGlobalSearch(e.target.value)} /></label>
          <div className="kiosk-mode-control"><span className="kiosk-mode-label">{mode === "ADMIN" ? "Admin Mode" : "Attendance Mode"}</span><button className={mode === "ADMIN" ? "kiosk-toggle on" : "kiosk-toggle"} disabled={modeBusy} onClick={toggleMode} aria-label="Toggle kiosk mode"><span/></button></div>
          <div className="notification-wrap">
            <button className="icon notification-btn" onClick={() => setNotificationsOpen(!notificationsOpen)} title="Notifications"><Bell/><span className="notification-dot"/></button>
            {notificationsOpen && <div className="notification-popover"><div className="notification-head"><b>Recent activity</b><button className="icon" onClick={() => setNotificationsOpen(false)}><X size={15}/></button></div>{data.logs.filter(x => ["attendance_punch","duplicate_punch","face_verification","fingerprint_verification"].includes(x.event)).slice(0,10).map(x => <button className="notification-row" key={x.id} onClick={() => { setNotificationsOpen(false); setLogFocus(x.id); window.history.pushState({}, "", `/logs?log=${x.id}`); setPage("logs"); }}><span className={x.success ? "notif-ok" : "notif-fail"}>{x.success ? <Check size={13}/> : <AlertCircle size={13}/>}</span><div><b>{x.event?.replaceAll("_", " ")}</b><small>{x.details || "No details"}</small><small>{x.timestamp ? formatServerDateTime(x.timestamp) : ""}</small></div><ChevronRight size={14}/></button>)}{!data.logs.some(x => ["attendance_punch","duplicate_punch","face_verification","fingerprint_verification"].includes(x.event)) && <p className="muted">No recent activity.</p>}</div>}
          </div>
          <button className="icon" onClick={() => setDark(!dark)}>{dark ? <Sun/> : <Moon/>}</button>
          <button className="icon" onClick={refresh} title="Refresh"><RefreshCw className={load ? "spin" : ""}/></button>
        </div>
      </header>
      <div className="banner"><span><b>SmartAttend kiosk</b><small>{data.devices.find(d=>d.device_id==="KIOSK_01")?.online ? (mode === "ADMIN" ? "Admin Mode · enrollment enabled" : "Attendance Mode · student scanning enabled") : "Kiosk offline · waiting for heartbeat"}</small></span><span className={data.devices.find(d=>d.device_id==="KIOSK_01")?.online ? "live online" : "live offline"}>● {data.devices.find(d=>d.device_id==="KIOSK_01")?.online ? "Live" : "Offline"}</span></div>
      <main id="main">
        {msg && <div className="notice"><AlertCircle size={17}/><span>{msg}</span><button onClick={() => setMsg("")}><X/></button></div>}
        {page === "dashboard" && <Dashboard data={data} mode={mode} />}
        {page === "students" && <Students data={data} refresh={refresh} msg={setMsg} mode={mode} />}
        {page === "attendance" && <AttendancePage data={data} msg={setMsg} />}
        {page === "timetable" && <TimetablePage data={data} refresh={refresh} msg={setMsg} />}
        {page === "manage" && <ManageData data={data} refresh={refresh} msg={setMsg} />}
        {page === "logs" && <LogsPage data={data} focus={logFocus} />}
        {page === "device" && <DevicePage rows={data.devices} msg={setMsg} onSettingsChange={setCaptureSettings} />}
        {page === "settings" && <SettingsPage msg={setMsg} mode={mode} />}
      </main>
      {mode === "ATTENDANCE" && captureSettings.face_capture_source === "PC" && captureSettings.attendance_mode !== "fingerprint_only" && <ContinuousFaceCapture mode={mode} onAttendance={refresh} msg={setMsg} />}
      {mode === "ATTENDANCE" && captureSettings.face_capture_source === "KIOSK" && <KioskFaceCapture msg={setMsg} deviceId="KIOSK_01" cameraUrl={data.devices.find(d => d.device_id === "KIOSK_01")?.camera_url} biometricRule={captureSettings.attendance_mode} onAttendance={refresh} />}
      <footer>SmartAttend <span>Local deployment · {new Date().toLocaleDateString()}</span></footer>
    </section>
    <button className="top" onClick={() => scrollTo({ top: 0, behavior: "smooth" })}><ArrowUp/></button>
    
  </div>;
}

function Title({ t, s, a }) { return <div className="title"><div><h1>{t}</h1><p>{s}</p></div>{a}</div>; }
function State({ I, l, v }) { return <div className="state"><I/><span><b>{l}</b><small>{v}</small></span><em>Active</em></div>; }

function Dashboard({ data, mode }) { const sm=data.summary; const activities=data.logs.filter(x=>["attendance_punch","duplicate_punch","face_verification","fingerprint_verification"].includes(x.event)); return <><Title t="Dashboard" s="Live overview of attendance, classes and kiosk activity."/><div className="stats">{[["Students",sm.total_students||0,Users],["Present today",sm.today_present||0,Check],["Late today",sm.today_late||0,Clock3],["Failed verifications",sm.failed_verifications||0,AlertCircle]].map(([l,v,I])=><div className="stat" key={l}><I/><small>{l}</small><strong>{v}</strong></div>)}</div><div className="cols dashboard-panels"><section className="panel"><h2>Recent attendance</h2><Table h={["Student","Batch","Class","Status","Time"]} r={data.attendance.slice(0,8).map(x=>[x.student_name||x.student_code||x.student_id,x.batch||"—",x.class_name||"—",x.status,x.check_in?formatServerTime(x.check_in):"—"])}/></section><section className="panel"><h2>Recent activity</h2><Table h={["Time","Event","Student","Result"]} r={activities.slice(0,8).map(x=>[formatServerTime(x.timestamp),x.event.replaceAll("_"," "),x.student_name||x.student_id||"—",x.success?"Success":"Failed"])}/></section></div></>; }

function Students({ data, refresh, msg, mode }) {
  const [batch, setBatch] = useState("ALL"); const [selected, setSelected] = useState(null); const [add, setAdd] = useState(false); const [addBatch, setAddBatch] = useState(false); const [edit, setEdit] = useState(null); const [verify, setVerify] = useState(null); const [batchDetails, setBatchDetails] = useState(null); const [batchEdit, setBatchEdit] = useState(null);
  const rows = data.students.filter(s => batch === "ALL" || String(s.batch_id) === batch);
  const guardAdmin = () => { if (mode !== "ADMIN") { msg("Attendance Mode is on. Switch the kiosk to Admin Mode to access this function."); return false; } return true; };
  async function removeBatch(b) { if (!confirm(`Delete ${b.name}? The batch must have no students or timetable entries.`)) return; try { await api.removeBatch(b.id); refresh(); msg("Batch deleted."); } catch(e) { msg(e.message); } }
  return <><Title t="Students" s="Manage students and their batches. Biometric administration requires Admin Mode." a={<div className="buttonrow"><button className="secondary" onClick={()=>setAddBatch(true)}><Plus size={16}/>Add batch</button><button className="primary" onClick={()=>setAdd(true)}><Plus size={16}/>Add student</button></div>} />
    <div className="toolbar"><select value={batch} onChange={e => setBatch(e.target.value)}><option value="ALL">All batches</option>{data.batches.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}</select><span className="muted">{rows.length} students</span></div>
    <section className="panel"><Table h={["Roll", "Name", "Batch", "Face", "Fingerprint", "Actions"]} r={rows.map(s => [s.student_code, <button className="link" onClick={() => setSelected(s)}>{s.name}</button>, s.batch || "Unassigned", s.face_enrolled ? "Enrolled" : "Pending", s.fingerprint_enrolled ? `Enrolled · ${s.fingerprint_id}` : "Pending", <div className="rowactions"><button className="small" onClick={() => setSelected(s)}><Eye size={14}/>View</button><button className="small" onClick={() => setEdit(s)}><Pencil size={14}/>Edit</button><button className="small" title={mode !== "ADMIN" ? "Switch kiosk to Admin Mode" : "Manage biometrics"} onClick={() => guardAdmin() && setVerify(s)}><Fingerprint size={14}/>Biometrics</button></div>])} /></section>
    <section className="panel"><div className="panelhead"><div><span className="panel-label">BATCH MANAGEMENT</span><h2>Batch Details</h2><p className="muted">{data.batches.length} batch{data.batches.length===1?"":"es"} · open a batch to view every student.</p></div><button className="secondary" onClick={()=>setAddBatch(true)}><Plus size={16}/>Add batch</button></div><div className="batch-cards">{data.batches.map(b=><article className="batch-card" key={b.id}><div className="batch-card-top"><div><small>{b.code}</small><h3>{b.name}</h3></div><span>{b.student_count ?? data.students.filter(s=>s.batch_id===b.id).length} students</span></div><p className="muted">{b.active ? "Active batch" : "Inactive batch"}</p><div className="buttonrow"><button className="small" onClick={()=>setBatchDetails(b)}><Eye size={14}/>Open batch</button><button className="small" onClick={()=>setBatchEdit(b)}><Pencil size={14}/>Edit</button><button className="small danger" onClick={()=>removeBatch(b)}><Trash2 size={14}/>Delete</button></div></article>)}</div></section>
    {addBatch && <BatchForm close={() => setAddBatch(false)} refresh={refresh} msg={msg}/>}
    {batchEdit && <BatchForm batch={batchEdit} close={()=>setBatchEdit(null)} refresh={refresh} msg={msg}/>}
    {batchDetails && <BatchDetails batch={batchDetails} data={data} close={()=>setBatchDetails(null)} onStudent={setSelected}/>}
    {add && <StudentForm batches={data.batches} close={() => setAdd(false)} refresh={refresh} msg={msg} />}
    {edit && <StudentEdit student={edit} batches={data.batches} close={() => setEdit(null)} refresh={refresh} msg={msg} />}
    {selected && <StudentProfile student={selected} close={() => setSelected(null)} />}
    {verify && <Biometrics student={verify} close={() => setVerify(null)} refresh={refresh} msg={msg}/>}
    <section className="panel"><h2>Admin verification tests</h2><p className="muted">These tests are administrative operations and are only available in Admin Mode.</p><div className="buttonrow"><button className="secondary" onClick={() => guardAdmin() && setVerify({ __verify: "face" })}><Camera size={16}/>Face verification</button><button className="secondary" onClick={() => guardAdmin() && setVerify({ __verify: "fingerprint" })}><Fingerprint size={16}/>Fingerprint verification</button></div></section>
  </>;
}

function BatchForm({ batch, close, refresh, msg }) { const [code,setCode]=useState(batch?.code||""); const [name,setName]=useState(batch?.name||""); const [active,setActive]=useState(batch?.active!==false); async function save(){try{if(batch) await api.updateBatch(batch.id,{code,name,active}); else await api.addBatch({code,name,active}); refresh(); msg(batch?"Batch updated.":"Batch created.");close();}catch(e){msg(e.message);}} return <Modal t={batch?`Edit batch · ${batch.name}`:"Add batch"} close={close}><Input l="Batch code" v={code} s={setCode}/><Input l="Batch name" v={name} s={setName}/><label className="field"><span>Batch status</span><select value={active?"active":"inactive"} onChange={e=>setActive(e.target.value==="active")}><option value="active">Active</option><option value="inactive">Inactive</option></select></label><button className="primary full" onClick={save}>{batch?"Save changes":"Create batch"}</button></Modal>; }

function BatchDetails({ batch, data, close, onStudent }) { const students=data.students.filter(s=>s.batch_id===batch.id); return <Modal t={`Batch · ${batch.name}`} close={close}><div className="batch-detail-head"><div><small>{batch.code}</small><h2>{batch.name}</h2></div><strong>{students.length} students</strong></div><Table h={["Roll","Student","Face","Fingerprint","Contact"]} r={students.map(s=>[s.student_code,<button className="link" onClick={()=>onStudent(s)}>{s.name}</button>,s.face_enrolled?"Enrolled":"Pending",s.fingerprint_enrolled?`Enrolled · ${s.fingerprint_id}`:"Pending",s.phone||s.email||"—"])}/></Modal>; }

function StudentForm({ batches, close, refresh, msg }) { const [f, setF] = useState({ student_code: "", name: "", phone: "", email: "", batch_id: "" }); const [busy, setBusy] = useState(false); async function save() { setBusy(true); try { await api.addStudent(f); refresh(); msg("Student created."); close(); } catch (e) { msg(e.message); } finally { setBusy(false); } } return <Modal t="Add student" close={close}><Input l="Roll number" v={f.student_code} s={v => setF({ ...f, student_code: v })}/><Input l="Full name" v={f.name} s={v => setF({ ...f, name: v })}/><Input l="Phone" v={f.phone} s={v => setF({ ...f, phone: v })}/><Input l="Email" v={f.email} s={v => setF({ ...f, email: v })}/><label className="field">Batch<select value={f.batch_id} onChange={e => setF({ ...f, batch_id: e.target.value })}><option value="">Select batch</option>{batches.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}</select></label><button className="primary full" disabled={busy} onClick={save}>{busy ? "Saving…" : "Create student"}</button></Modal>; }
function StudentEdit({ student, batches, close, refresh, msg }) { const [f, setF] = useState({ student_code: student.student_code, name: student.name, phone: student.phone || "", email: student.email || "", batch_id: student.batch_id || "" }); async function save() { try { await api.updateStudent(student.id, f); refresh(); msg("Student updated."); close(); } catch (e) { msg(e.message); } } async function remove() { if (!confirm(`Delete ${student.name}? This removes attendance and biometric records.`)) return; try { const result = await api.removeStudent(student.id); refresh(); msg(result.sensor_cleanup_queued ? "Student deleted. AS608 fingerprint removal is queued and will complete when the kiosk is in Admin Mode." : "Student deleted."); close(); } catch (e) { msg(e.message); } } return <Modal t={`Edit · ${student.name}`} close={close}><Input l="Roll number" v={f.student_code} s={v => setF({ ...f, student_code: v })}/><Input l="Full name" v={f.name} s={v => setF({ ...f, name: v })}/><Input l="Phone" v={f.phone} s={v => setF({ ...f, phone: v })}/><Input l="Email" v={f.email} s={v => setF({ ...f, email: v })}/><label className="field">Batch<select value={f.batch_id} onChange={e => setF({ ...f, batch_id: e.target.value })}><option value="">Unassigned</option>{batches.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}</select></label><div className="buttonrow"><button className="primary" onClick={save}>Save changes</button><button className="danger" onClick={remove}><Trash2 size={16}/>Delete</button></div></Modal>; }

function Biometrics({ student, close, refresh, msg }) {
  if (student.__verify === "face") return <FaceVerify close={close} refresh={refresh}/>;
  if (student.__verify === "fingerprint") return <FingerprintVerify close={close} refresh={refresh}/>;
  return <Modal t={`Biometrics · ${student.name}`} close={close}><p className="muted">The backend and kiosk both enforce Admin Mode for enrollment. Switch the kiosk to Admin Mode before starting.</p><FaceEnroll student={student} refresh={refresh} msg={msg}/><hr/><FingerprintEnroll student={student} refresh={refresh} msg={msg}/></Modal>;
}

function FaceEnroll({ student, refresh, msg }) {
  const video = useRef(null); const canvas = useRef(null); const [stream, setStream] = useState(null);
  const [source, setSource] = useState("PC"); const [cameraUrl, setCameraUrl] = useState(null); const [state, setState] = useState("Choose a camera source.");
  useEffect(() => () => stream?.getTracks().forEach(t => t.stop()), [stream]);
  useEffect(() => { if (source === "KIOSK") api.devices().then(x => setCameraUrl(x.devices?.find(d => d.device_id === "KIOSK_01")?.camera_url || null)).catch(() => setCameraUrl(null)); }, [source]);
  async function start() {
    if (source === "PC") {
      try { const s = await navigator.mediaDevices.getUserMedia({ video: true, audio: false }); setStream(s); if (video.current) { video.current.srcObject = s; await video.current.play(); } setState("Position the face inside the frame."); }
      catch { setState("Camera access was denied."); }
    } else setState(cameraUrl ? "Kiosk camera ready. Capture a frame when the face is visible." : "Waiting for kiosk heartbeat/camera…");
  }
  async function capture() {
    setState("Capturing…");
    try {
      let image;
      if (source === "PC") {
        if (!video.current?.videoWidth) return; canvas.current.width = video.current.videoWidth; canvas.current.height = video.current.videoHeight; canvas.current.getContext("2d").drawImage(video.current, 0, 0); image = canvas.current.toDataURL("image/jpeg", .9);
      } else {
        if (!cameraUrl) throw new Error("Kiosk camera is not available. Check device heartbeat.");
        const response = await fetch(`${cameraUrl}?t=${Date.now()}`, { cache: "no-store" }); if (!response.ok) throw new Error("Kiosk camera frame unavailable");
        const blob = await response.blob(); const url = URL.createObjectURL(blob); const im = new Image();
        image = await new Promise((resolve, reject) => { im.onload = () => { canvas.current.width = im.naturalWidth; canvas.current.height = im.naturalHeight; canvas.current.getContext("2d").drawImage(im, 0, 0); URL.revokeObjectURL(url); resolve(canvas.current.toDataURL("image/jpeg", .9)); }; im.onerror = reject; im.src = url; });
      }
      await api.faceEnroll(student.id, image); setState(`Face enrolled successfully from ${source === "PC" ? "this device" : "SmartAttend Kiosk"}.`); refresh();
    } catch (e) { setState(e.message); msg(e.message); }
  }
  return <div className="panel inset"><h3>Face enrollment</h3><p className="muted">Capture the student's face from either the administrator device or the physical SmartAttend kiosk.</p><div className="source-toggle"><button className={source === "PC" ? "source-btn active" : "source-btn"} onClick={() => setSource("PC")}>This device</button><button className={source === "KIOSK" ? "source-btn active" : "source-btn"} onClick={() => setSource("KIOSK")}>SmartAttend Kiosk</button></div>{source === "PC" && stream && <video ref={video} className="camera" muted playsInline/>}{source === "KIOSK" && cameraUrl && <img className="camera" src={`${cameraUrl}?t=${Date.now()}`} alt="SmartAttend kiosk camera"/>}<canvas ref={canvas} hidden/><p className="muted">{state}</p><div className="buttonrow"><button className="secondary" onClick={start}>{source === "PC" ? <><Camera size={16}/>Start camera</> : <><Video size={16}/>Check kiosk camera</>}</button><button className="primary" onClick={capture}><Camera size={16}/>Capture & enroll</button></div></div>;
}
function FingerprintEnroll({ student, refresh, msg }) {
  const [state, setState] = useState("Ready."); const [phase,setPhase]=useState("idle"); const timerRef=useRef(null);
  useEffect(()=>()=>timerRef.current&&clearInterval(timerRef.current),[]);
  async function start(){
    if (timerRef.current) clearInterval(timerRef.current); setPhase("running"); setState("Queueing enrollment at the AS608…");
    try { const queued=await api.fingerprintEnroll(student.id,{source:"Kiosk",device_id:"KIOSK_01"}); const commandId=queued.command_id; setState("Queued. Waiting for kiosk…"); const startedAt=Date.now();
      timerRef.current=setInterval(async()=>{ try { const r=await api.fingerprintEnrollmentStatus(commandId); if(r.found&&(r.status==="COMPLETED"||r.status==="FAILED")){ clearInterval(timerRef.current); timerRef.current=null; refresh(); if(r.result_success){setPhase("success");setState("Fingerprint enrolled successfully. The AS608 template is stored.");} else {setPhase("failed");setState(`Enrollment failed: ${r.result_details||"Unknown sensor error"}`);} } else if(Date.now()-startedAt>90000){clearInterval(timerRef.current);timerRef.current=null;setPhase("failed");setState("Enrollment timed out. Check the kiosk and AS608 connection, then retry.");} } catch(e){} },800);
    } catch(e){setPhase("failed");setState(e.message);msg(e.message);}
  }
  return <div className="panel inset"><h3>Fingerprint enrollment</h3><p className="muted">Enrollment uses the kiosk AS608 sensor and requires two matching scans. Existing fingerprints are detected before a new template is stored.</p><div className={phase==="success"?"successbox":phase==="failed"?"errorbox":"enroll-status"}>{phase==="success"?<Check size={17}/>:phase==="failed"?<AlertCircle size={17}/>:<Fingerprint size={17}/>}<span>{state}</span></div><div className="buttonrow"><button className="primary" disabled={phase==="running"} onClick={start}><Fingerprint size={16}/>{phase==="failed"?"Retry enrollment":phase==="success"?"Enroll again":"Start AS608 enrollment"}</button>{(phase==="success"||phase==="failed")&&<button className="secondary" onClick={()=>{setPhase("idle");setState("Ready.");}}>Back</button>}</div></div>; }

function FaceVerify({ close }) { const video = useRef(null); const canvas = useRef(null); const [stream, setStream] = useState(null); const [state, setState] = useState("Start camera."); const [person, setPerson] = useState(null); async function start() { const s = await navigator.mediaDevices.getUserMedia({ video: true }); setStream(s); video.current.srcObject = s; await video.current.play(); setState("Ready."); } async function verify() { canvas.current.width = video.current.videoWidth; canvas.current.height = video.current.videoHeight; canvas.current.getContext("2d").drawImage(video.current, 0, 0); setState("Recognizing…"); try { const r = await api.faceVerify(canvas.current.toDataURL("image/jpeg", .9)); setPerson(r.recognized ? r.student : null); setState(r.recognized ? "Recognized." : (r.reason === "no_face" ? "No face detected." : "Face not recognized.")); } catch (e) { setState(e.message); } } useEffect(() => () => stream?.getTracks().forEach(t => t.stop()), [stream]); return <Modal t="Face verification" close={close}><button className="secondary full" onClick={start}><Camera size={16}/>Start camera</button>{stream && <video ref={video} className="camera" muted/>}<canvas ref={canvas} hidden/><p className="muted">{state}</p>{person && <div className="successbox"><Check/><b>{person.student_code} · {person.name}</b></div>}<button className="primary full" disabled={!stream} onClick={verify}>Verify face</button></Modal>; }

function FingerprintVerify({ close, refresh }) { const [started, setStarted] = useState(false); const [state, setState] = useState("Ready."); const [result, setResult] = useState(null); const since = useRef(null); useEffect(() => { if (!started) return; const timer = setInterval(async () => { try { const r = await api.fingerprintLatest(since.current); if (r.found) { setResult(r.result); setState(r.result.success ? "Fingerprint recognized." : "Fingerprint not registered."); clearInterval(timer); refresh(); } } catch (e) { setState(e.message); } }, 700); return () => clearInterval(timer); }, [started, refresh]); async function start() { since.current = new Date().toISOString(); try { await api.fingerprintTest({ device_id: "KIOSK_01" }); setStarted(true); setState("Place a finger on the AS608 at the kiosk."); } catch (e) { setState(e.message); } } return <Modal t="Fingerprint verification" close={close}><div className="verifyicon"><Fingerprint size={42}/></div><p className="muted">{state}</p>{result && <div className={result.success ? "successbox" : "errorbox"}>{result.success ? <Check/> : <AlertCircle/>}<b>{result.student ? `${result.student.student_code} · ${result.student.name}` : "Fingerprint not registered"}</b></div>}<button className="primary full" disabled={started} onClick={start}>{started ? "Waiting at kiosk…" : "Start fingerprint test"}</button></Modal>; }

function StudentProfile({ student, close }) { const [months, setMonths] = useState(15); const [history, setHistory] = useState({ attendance: [], overall_percentage: 0 }); const [img, setImg] = useState(null); const [selectedAttendance, setSelectedAttendance] = useState(null); useEffect(() => { api.studentAttendance(student.id, months).then(setHistory).catch(() => {}); }, [student.id, months]); useEffect(() => { if (student.face_enrolled) api.faceImage(student.id).then(x => setImg(x.image)).catch(() => setImg(null)); }, [student.id, student.face_enrolled]); return <Modal t={`Student · ${student.name}`} close={close}><div className="profile"><div className="profilephoto">{img ? <img src={img} alt="Face"/> : <Users size={42}/>}</div><div><h2>{student.name}</h2><p className="muted">{student.student_code}</p></div></div><div className="detailgrid"><Detail l="Batch" v={student.batch || "Unassigned"}/><Detail l="Phone" v={student.phone || "Not added"}/><Detail l="Email" v={student.email || "Not added"}/><Detail l="Face" v={student.face_enrolled ? "Enrolled" : "Not enrolled"}/><Detail l="Fingerprint" v={student.fingerprint_enrolled ? `Enrolled · ID ${student.fingerprint_id}` : "Not enrolled"}/><Detail l="Overall attendance" v={`${history.overall_percentage || 0}%`}/></div><h3>Attendance history</h3><select value={months} onChange={e => setMonths(+e.target.value)}><option value="3">3 months</option><option value="6">6 months</option><option value="9">9 months</option><option value="12">12 months</option><option value="15">15 months</option></select><Table h={["Date", "Class", "Subject", "Time", "Status", "Biometric details"]} r={history.attendance.map(x => [x.attendance_date, x.class_name || "—", x.subject || "—", x.check_in ? formatServerTime(x.check_in) : "—", x.status, <button className="small" onClick={() => setSelectedAttendance(x.id)}><Eye size={14}/>View</button>])}/>{selectedAttendance && <AttendanceInfo attendanceId={selectedAttendance} close={() => setSelectedAttendance(null)}/>}</Modal>; }
function Detail({ l, v }) { return <div className="detail"><small>{l}</small><b>{v}</b></div>; }

function AttendancePage({ data, msg }) {
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [month, setMonth] = useState(new Date().toISOString().slice(0, 7));
  const [from, setFrom] = useState(new Date(Date.now() - 6 * 86400000).toISOString().slice(0, 10));
  const [to, setTo] = useState(new Date().toISOString().slice(0, 10));
  const [view, setView] = useState("day");
  const [result, setResult] = useState({ classes: [], batches: [] });
  const [selected, setSelected] = useState(null);
  const [exportOpen, setExportOpen] = useState(false);

  useEffect(() => {
    const params = view === "day" ? { date, view } : view === "month" ? { month, view } : { from, to, view };
    api.attendanceDashboard(params).then(setResult).catch(e => msg(e.message));
  }, [view, date, month, from, to]);

  return <><Title t="Attendance" s="Day-wise, month-wise and time-period-wise attendance with batch class cards." a={<button className="secondary" onClick={() => setExportOpen(true)}><FileSpreadsheet size={16}/>Export Data</button>}/>
    <div className="toolbar">
      <label>View<select value={view} onChange={e => setView(e.target.value)}><option value="day">Day-wise</option><option value="month">Month-wise</option><option value="period">Time-period-wise</option></select></label>
      {view === "day" && <label>Date<input type="date" value={date} onChange={e => setDate(e.target.value)}/></label>}
      {view === "month" && <label>Month<input type="month" value={month} onChange={e => setMonth(e.target.value)}/></label>}
      {view === "period" && <><label>From<input type="date" value={from} onChange={e => setFrom(e.target.value)}/></label><label>To<input type="date" value={to} onChange={e => setTo(e.target.value)}/></label></>}
    </div>
    {view === "day" ? <div className="batch-cards">
      {result.classes?.length ? Object.entries(result.classes.reduce((m, c) => { (m[c.batch_name || c.batch_code] ||= []).push(c); return m; }, {})).map(([batch, list]) => <section className="panel" key={batch}><div className="panelhead"><div><span className="panel-label">BATCH</span><h2>{batch}</h2></div><span className="muted">{list.length} classes</span></div>{list.map(c => <button className="class-row" key={c.id} onClick={() => setSelected(c)}><span><b>{c.class_name}</b><small>{c.subject} · {c.start_time} — {c.end_time}</small></span><strong>{c.percentage}%</strong><span className={`status ${c.status.toLowerCase()}`}>{c.status}</span></button>)}</section>) : <section className="panel"><div className="empty">No timetable classes for this date.</div></section>}
    </div> : <section className="panel"><h2>{view === "month" ? `Month summary · ${month}` : `Period summary · ${from} to ${to}`}</h2><Table h={["Batch", "Classes", "Attendance", "Status"]} r={(result.batches || []).map(x => [x.batch_name || x.batch_code, x.classes, `${x.percentage}%`, x.status])}/></section>}
    {selected && <ClassDetail entry={selected} date={date} close={() => setSelected(null)}/>}
    {exportOpen && <ExportModal data={data} msg={msg} close={() => setExportOpen(false)}/>}
  </>;
}

function ClassDetail({ entry, date, close }) {
  const [data, setData] = useState(null); const [search, setSearch] = useState(""); const [filter, setFilter] = useState("ALL"); const [sort, setSort] = useState("name"); const [selected, setSelected] = useState(null);
  useEffect(() => { api.classAttendance(entry.id, date).then(setData).catch(() => {}); }, [entry.id, date]);
  if (!data) return <Modal t={`${entry.class_name} · ${date}`} close={close}><p className="muted">Loading…</p></Modal>;
  let rows = data.students.filter(x => filter === "ALL" || x.status === filter).filter(x => !search || `${x.student.name} ${x.student.student_code}`.toLowerCase().includes(search.toLowerCase()));
  rows.sort((a, b) => sort === "status" ? a.status.localeCompare(b.status) : a.student.name.localeCompare(b.student.name));
  return <Modal t={`${entry.class_name} · ${entry.subject}`} close={close}><p className="muted">{entry.start_time} — {entry.end_time} · {data.percentage}% attendance</p><div className="toolbar"><input placeholder="Search student…" value={search} onChange={e => setSearch(e.target.value)}/><select value={filter} onChange={e => setFilter(e.target.value)}><option>ALL</option><option>PRESENT</option><option>LATE</option><option>ABSENT</option></select><select value={sort} onChange={e => setSort(e.target.value)}><option value="name">Sort by name</option><option value="status">Sort by status</option></select></div><Table h={["Roll", "Student", "Status", "Time", "Biometric details"]} r={rows.map(x => [x.student.student_code, x.student.name, x.status, x.attendance?.check_in ? formatServerTime(x.attendance.check_in) : "—", x.attendance ? <button className="small" onClick={() => setSelected(x.attendance.id)}><Eye size={14}/>View</button> : "—"])}/>{selected && <AttendanceInfo attendanceId={selected} close={() => setSelected(null)}/>}</Modal>;
}

function AttendanceInfo({ attendanceId, close }) { const [data, setData] = useState(null); useEffect(() => { api.attendanceDetails(attendanceId).then(setData).catch(() => {}); }, [attendanceId]); return <Modal t="Attendance details" close={close}>{!data ? <p className="muted">Loading…</p> : <><div className="detail-grid"><State I={Users} l="Student" v={`${data.attendance.student_code} · ${data.attendance.student_name}`}/><State I={Clock3} l="Attendance time" v={data.attendance.check_in ? formatServerDateTime(data.attendance.check_in) : "—"}/><State I={Check} l="Status" v={data.attendance.status}/><State I={Monitor} l="Device" v={data.attendance.device_id || "—"}/></div><h3>Biometric scans</h3><Table h={["Method", "Source", "Date & time", "Device", "Result", "Details"]} r={(data.biometric_events || []).map(e => [e.method, e.source, formatServerDateTime(e.timestamp), e.device_id || "—", e.success ? "Success" : "Failed", e.details || "—"])}/></>}</Modal>; }

function TimetablePage({ data, refresh, msg }) {
  const [batch, setBatch] = useState("ALL");
  const [rows, setRows] = useState([]);
  const [form, setForm] = useState({ batch_id: "", day_of_week: 0, subject: "", class_name: "", start_time: "09:00", end_time: "10:00", late_after_minutes: 10, buffer_before_minutes: 0, buffer_after_minutes: 0 });
  const [edit, setEdit] = useState(null);
  async function loadRows() { try { setRows((await api.timetable(batch === "ALL" ? undefined : batch)).timetable); } catch (e) { msg(e.message); } }
  useEffect(() => { loadRows(); }, [batch]);
  async function save() { try { await api.addTimetable({ ...form, batch_id: +form.batch_id, day_of_week: +form.day_of_week, late_after_minutes: +form.late_after_minutes, buffer_before_minutes: +form.buffer_before_minutes, buffer_after_minutes: +form.buffer_after_minutes }); await loadRows(); refresh(); msg("Timetable entry saved."); } catch (e) { msg(e.message); } }
  async function remove(id) { if (!confirm("Remove this timetable class?")) return; try { await api.removeTimetable(id); await loadRows(); refresh(); msg("Timetable entry removed."); } catch (e) { msg(e.message); } }
  async function update(id, values) { try { await api.updateTimetable(id, { ...values, batch_id: +values.batch_id, day_of_week: +values.day_of_week, late_after_minutes: +values.late_after_minutes, buffer_before_minutes: +values.buffer_before_minutes, buffer_after_minutes: +values.buffer_after_minutes }); setEdit(null); await loadRows(); refresh(); msg("Timetable class updated."); } catch (e) { msg(e.message); } }
  return <><Title t="Timetable" s="Maintain day-wise, class-wise and time-wise schedules for every batch."/><div className="cols"><section className="panel"><h2>Add class</h2><label className="field">Batch<select value={form.batch_id} onChange={e => setForm({ ...form, batch_id: e.target.value })}><option value="">Select batch</option>{data.batches.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}</select></label><label className="field">Day<select value={form.day_of_week} onChange={e => setForm({ ...form, day_of_week: e.target.value })}>{DAYS.map((d, i) => <option value={i} key={d}>{d}</option>)}</select></label><Input l="Class" v={form.class_name} s={v => setForm({ ...form, class_name: v })}/><Input l="Subject" v={form.subject} s={v => setForm({ ...form, subject: v })}/><div className="formgrid2"><Input l="Start" v={form.start_time} s={v => setForm({ ...form, start_time: v })} type="time"/><Input l="End" v={form.end_time} s={v => setForm({ ...form, end_time: v })} type="time"/></div><Input l="Late after (minutes)" v={form.late_after_minutes} s={v => setForm({ ...form, late_after_minutes: v })} type="number"/><div className="formgrid2"><Input l="Buffer before (minutes)" v={form.buffer_before_minutes} s={v => setForm({ ...form, buffer_before_minutes: v })} type="number"/><Input l="Buffer after (minutes)" v={form.buffer_after_minutes} s={v => setForm({ ...form, buffer_after_minutes: v })} type="number"/></div><button className="primary full" onClick={save}>Save timetable entry</button></section><section className="panel"><div className="toolbar"><select value={batch} onChange={e => setBatch(e.target.value)}><option value="ALL">All batches</option>{data.batches.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}</select></div><Table h={["Batch", "Day", "Class", "Subject", "Time", "Late", "Actions"]} r={rows.map(x => [x.batch_name, DAYS[x.day_of_week], x.class_name, x.subject, `${x.start_time} — ${x.end_time}`, `${x.late_after_minutes ?? 10} min`, <div className="rowactions"><button className="small" onClick={() => setEdit(x)}><Pencil size={14}/>Edit</button><button className="small danger" onClick={() => remove(x.id)}><Trash2 size={14}/>Delete</button></div>])}/></section></div>{edit&&<TimetableEdit entry={edit} batches={data.batches} close={()=>setEdit(null)} save={update}/>}</>;
}

function TimetableEdit({ entry, batches, close, save }) {
  const [f, setF] = useState({ batch_id: entry.batch_id, day_of_week: entry.day_of_week, subject: entry.subject, class_name: entry.class_name, start_time: entry.start_time, end_time: entry.end_time, late_after_minutes: entry.late_after_minutes ?? 10, buffer_before_minutes: entry.buffer_before_minutes ?? 0, buffer_after_minutes: entry.buffer_after_minutes ?? 0 });
  return <Modal t={`Edit class · ${entry.class_name}`} close={close}><label className="field">Batch<select value={f.batch_id} onChange={e=>setF({...f,batch_id:e.target.value})}>{batches.map(b=><option value={b.id} key={b.id}>{b.name}</option>)}</select></label><label className="field">Day<select value={f.day_of_week} onChange={e=>setF({...f,day_of_week:e.target.value})}>{DAYS.map((d,i)=><option value={i} key={d}>{d}</option>)}</select></label><Input l="Class" v={f.class_name} s={v=>setF({...f,class_name:v})}/><Input l="Subject" v={f.subject} s={v=>setF({...f,subject:v})}/><div className="formgrid2"><Input l="Start" v={f.start_time} s={v=>setF({...f,start_time:v})} type="time"/><Input l="End" v={f.end_time} s={v=>setF({...f,end_time:v})} type="time"/></div><Input l="Late after (minutes)" v={f.late_after_minutes} s={v=>setF({...f,late_after_minutes:v})} type="number"/><div className="formgrid2"><Input l="Buffer before (minutes)" v={f.buffer_before_minutes} s={v=>setF({...f,buffer_before_minutes:v})} type="number"/><Input l="Buffer after (minutes)" v={f.buffer_after_minutes} s={v=>setF({...f,buffer_after_minutes:v})} type="number"/></div><button className="primary full" onClick={()=>save(entry.id,f)}>Save changes</button></Modal>;
}

function ManageData({ data, refresh, msg }) {
  const [retention,setRetention]=useState(15); const [exportOpen,setExportOpen]=useState(false); const [deleteInfoOpen,setDeleteInfoOpen]=useState(false); const [deleteType,setDeleteType]=useState("student"); const [target,setTarget]=useState(""); const [wipeState,setWipeState]=useState("idle");
  async function cleanup(){if(!confirm(`Delete attendance and verification logs older than ${retention} months?`))return;try{await api.saveSettings({retention_months:retention});const x=await api.cleanup();msg(`Cleanup complete: ${x.attendance_deleted} attendance rows and ${x.logs_deleted} logs removed.`);refresh();}catch(e){msg(e.message);}}
  useEffect(()=>{setTarget("");},[deleteType]);
  async function deleteSelected(){
    if(deleteType==="fingerprint"){await wipeFingerprint();return;}
    if(!target){msg("Select the information you want to delete first.");return;}
    try{
      if(deleteType==="student"){const s=data.students.find(x=>String(x.id)===String(target)); if(!s)return; if(!confirm(`Delete ${s.name} and all of their stored records?`))return; const r=await api.removeStudent(s.id); msg(r.sensor_cleanup_queued?"Student deleted. AS608 fingerprint removal is queued.":"Student deleted.");}
      if(deleteType==="batch"){const b=data.batches.find(x=>String(x.id)===String(target)); if(!b)return; if(!confirm(`Delete batch ${b.name}? It must have no students or timetable classes.`))return; await api.removeBatch(b.id); msg("Batch deleted.");}
      if(deleteType==="face"){const s=data.students.find(x=>String(x.id)===String(target)); if(!s)return; if(!confirm(`Remove the stored face biometric for ${s.name}?`))return; await api.removeFace(s.id); msg("Face biometric removed.");}
      setTarget(""); refresh();
    }catch(e){msg(e.message);}
  }
  async function wipeFingerprint(){
    if(!confirm("This will permanently clear every fingerprint template stored inside the AS608 sensor and remove all fingerprint mappings from SmartAttend. Continue?")) return;
    setWipeState("running");
    try { const r=await api.fingerprintWipe(); const started=Date.now(); const timer=setInterval(async()=>{ try { const x=await api.fingerprintWipeStatus(r.command_id); if(x.found&&(x.status==="COMPLETED"||x.status==="FAILED")){clearInterval(timer); setWipeState(x.result_success?"success":"failed"); msg(x.result_success?"AS608 fingerprint database wiped completely.":(x.result_details||"AS608 wipe failed.")); refresh();} else if(Date.now()-started>90000){clearInterval(timer);setWipeState("failed");msg("AS608 wipe timed out. Keep the kiosk in Admin Mode and check the sensor.");} } catch(e){} },800); } catch(e){setWipeState("failed");msg(e.message);}
  }
  const targetOptions = deleteType==="batch" ? data.batches : data.students;
  return <><Title t="Manage Data" s="Export attendance and safely manage stored system information."/><div className="cols"><section className="panel"><h2>Export attendance</h2><p className="muted">Download attendance as an Excel workbook with student, class, date, status and biometric verification details.</p><button className="primary" onClick={()=>setExportOpen(true)}><FileSpreadsheet size={16}/>Export attendance</button></section><section className="panel"><h2>Delete old data</h2><p className="muted">Student identity and biometric enrollment records are preserved. Only historical attendance and verification logs are removed.</p><label className="field">Retention period<select value={retention} onChange={e=>setRetention(+e.target.value)}>{RETENTION_OPTIONS.map(x=><option value={x} key={x}>{x} months</option>)}</select></label><button className="danger" onClick={cleanup}><Trash2 size={16}/>Delete old data</button></section></div><section className="panel"><div className="panelhead"><div><h2>Delete info</h2><p className="muted">Clears selected information. Fingerprint deletion can wipe the complete AS608 template database.</p></div><button className="secondary" onClick={()=>setDeleteInfoOpen(v=>!v)}>{deleteInfoOpen?<ChevronDown size={16}/>:<Database size={16}/>}Delete info</button></div>{deleteInfoOpen&&<div className="delete-info-box"><label className="field">Information to delete<select value={deleteType} onChange={e=>setDeleteType(e.target.value)}><option value="student">Student details</option><option value="batch">Batch details</option><option value="face">Biometrics — face</option><option value="fingerprint">Biometrics — fingerprint (wipe entire AS608)</option></select></label>{deleteType!=="fingerprint"&&<label className="field">Select {deleteType==="batch"?"batch":"student"}<select value={target} onChange={e=>setTarget(e.target.value)}><option value="">Select…</option>{targetOptions.map(x=><option value={x.id} key={x.id}>{deleteType==="batch"?`${x.name} · ${x.code}`:`${x.name} · ${x.student_code}`}</option>)}</select></label>}{deleteType==="student"&&<p className="muted">Deletes the selected student's attendance, verification records, face enrollment and mapped fingerprint. The physical AS608 removal is queued and processed by the kiosk in Admin Mode.</p>}{deleteType==="batch"&&<p className="muted">Deletes the selected batch only when it has no students or timetable classes.</p>}{deleteType==="face"&&<p className="muted">Removes only the selected student's stored face biometric. Fingerprint and student data remain untouched.</p>}{deleteType==="fingerprint"&&<div className="errorbox"><AlertCircle size={17}/><span>This permanently wipes <b>all</b> fingerprint templates stored in the AS608 and clears all fingerprint mappings in SmartAttend. The kiosk must be in Admin Mode.</span></div>}<div className="buttonrow">{deleteType!=="fingerprint"&&<button className="danger" onClick={deleteSelected}><Trash2 size={16}/>Delete selected</button>}{deleteType==="fingerprint"&&<button className="danger" disabled={wipeState==="running"} onClick={wipeFingerprint}><Fingerprint size={16}/>{wipeState==="running"?"Wiping AS608…":"Wipe entire AS608 fingerprint database"}</button>}{wipeState==="success"&&<span className="successbox">AS608 cleared successfully.</span>}{wipeState==="failed"&&<span className="errorbox">Wipe failed or timed out. Check kiosk Admin Mode.</span>}</div></div>}</section>{exportOpen&&<ExportModal msg={msg} close={()=>setExportOpen(false)}/>}</>;
}

function ExportPage({ data, msg, close }) { return <><Title t="Export Data" s="Filter attendance and download an Excel workbook."/><ExportModal data={data} msg={msg} close={close}/></>; }
function DeletePage({ refresh, msg }) { const [months, setMonths] = useState(15); async function save() { try { await api.saveSettings({ retention_months: months }); msg(`Retention period set to ${months} months.`); } catch (e) { msg(e.message); } } async function cleanup() { if (!confirm(`Delete attendance and verification logs older than ${months} months?`)) return; try { await api.saveSettings({ retention_months: months }); const x = await api.cleanup(); msg(`Deleted ${x.attendance_deleted} attendance rows and ${x.logs_deleted} logs.`); refresh(); } catch (e) { msg(e.message); } } return <><Title t="Delete Data" s="Configure and run attendance/verification data retention cleanup."/><section className="panel settings"><h2>Retention period</h2><p className="muted">Default retention is 15 months. Student identity records are retained.</p><label className="field">Delete data older than<select value={months} onChange={e => setMonths(+e.target.value)}>{RETENTION_OPTIONS.map(x => <option value={x} key={x}>{x} months</option>)}</select></label><div className="buttonrow"><button className="secondary" onClick={save}>Save retention</button><button className="danger" onClick={cleanup}><Trash2 size={16}/>Delete old data now</button></div></section></>; }

function ExportModal({ close, msg }) { const [from, setFrom] = useState(new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10)); const [to, setTo] = useState(new Date().toISOString().slice(0, 10)); const [batch, setBatch] = useState(""); const [batches, setBatches] = useState([]); const [busy, setBusy] = useState(false); useEffect(() => { api.batches().then(x => setBatches(x.batches)).catch(() => {}); }, []); async function downloadFile() { setBusy(true); try { const blob = await api.exportAttendance({ from, to, batch_id: batch }); const url = URL.createObjectURL(blob); const a = document.createElement("a"); a.href = url; a.download = `SmartAttend_Attendance_${from}_${to}.xlsx`; a.click(); URL.revokeObjectURL(url); msg("Excel export downloaded."); close?.(); } catch (e) { msg(e.message); } finally { setBusy(false); } } return <Modal t="Export Data" close={close || (() => {})}><label className="field">From date<input type="date" value={from} onChange={e => setFrom(e.target.value)}/></label><label className="field">To date<input type="date" value={to} onChange={e => setTo(e.target.value)}/></label><label className="field">Batch<select value={batch} onChange={e => setBatch(e.target.value)}><option value="">All batches</option>{batches.map(b => <option value={b.id} key={b.id}>{b.name}</option>)}</select></label><div className="successbox"><FileSpreadsheet size={18}/><span>Excel columns include roll number, student name, batch, date, class, subject, status, attendance time, check-in/out and biometric verification.</span></div><button className="primary full" disabled={busy} onClick={downloadFile}><Download size={16}/>{busy ? "Preparing…" : "Download Excel"}</button></Modal>; }

function LogsPage({ data, focus }) {
  const [search,setSearch]=useState("");
  const q=search.toLowerCase();
  const rows=data.logs.filter(x=>!q||[x.event,x.method,x.source,x.student_name,x.student_id,x.details].join(" ").toLowerCase().includes(q));
  useEffect(()=>{ if (focus) document.getElementById(`log-${focus}`)?.scrollIntoView({block:"center",behavior:"smooth"}); },[focus]);
  return <><Title t="Verification Logs" s="Every biometric attempt, attendance punch and duplicate punch is recorded here." a={<label className="search log-search"><Search size={16}/><input placeholder="Search verification logs…" value={search} onChange={e=>setSearch(e.target.value)}/></label>}/><section className="panel"><Table h={["Time","Method","Source","Event","Student","Result","Details"]} r={rows.map(x=>[<span id={`log-${x.id}`} className={String(x.id)===String(focus)?"log-focus":""}>{formatServerDateTime(x.timestamp)}</span>,x.method||"—",x.source||"—",x.event,x.student_name||x.student_id||"—",x.success?"Success":"Failed",x.details||"—"])}/></section></>; }

function DevicePage({ rows, msg, onSettingsChange }) { const [openWifi,setOpenWifi]=useState({}); const [ssid,setSsid]=useState(""); const [pass,setPass]=useState(""); const [settings,setSettings]=useState({attendance_mode:"fingerprint_only",face_capture_source:"PC",fingerprint_capture_source:"KIOSK"}); const adminMode=rows.some(d=>d.mode==="ADMIN"); useEffect(()=>{api.settings().then(x=>setSettings(x.settings)).catch(()=>{});},[]); async function update(key,value){ if(!adminMode){msg("Attendance Mode is on. Switch the kiosk to Admin Mode to change device capture settings.");return;} try{const saved=await api.saveSettings({[key]:value});setSettings(saved.settings);onSettingsChange?.(saved.settings);msg("Device capture setting updated.");}catch(e){msg(e.message);} } return <><Title t="Device" s="Live kiosk health, attendance capture sources and Wi-Fi controls."/><div className="devicegrid">{rows.length?rows.map(d=>{const online=!!d.online; const isAdmin=d.mode==="ADMIN"; return <section className="panel device-card" key={d.device_id}><div className="device-head"><div><h2>{d.name}</h2><small className={online?"status-good":"status-bad"}>● {online?"Connected":"Offline"}</small></div><span className="device-mode">{isAdmin?"Admin Mode":"Attendance Mode"}</span></div><div className="device-status-grid"><State I={Monitor} l="Kiosk" v={online?"Live":"Offline"}/><State I={Video} l="OV3660 camera" v={settings.face_capture_source==="KIOSK"?(online?"Connected · Kiosk":"Offline · Kiosk unavailable"):"PC input"}/><State I={Fingerprint} l="AS608 fingerprint" v={settings.fingerprint_capture_source==="KIOSK"?(online?"Connected · AS608":"Offline · sensor unavailable"):"PC input"}/></div><div className="capture-device-setting"><div className="capture-setting-title"><div><h3>Attendance Capture Mode</h3><p className="muted">Choose what this kiosk accepts and where each biometric comes from.</p></div><span className="device-rule">{settings.attendance_mode==="face_and_fingerprint"?"Face + Fingerprint":settings.attendance_mode==="face_only"?"Face only":"Fingerprint only"}</span></div><label className="field">Biometric rule<select value={settings.attendance_mode} onChange={e=>update("attendance_mode",e.target.value)}><option value="face_and_fingerprint">Face + fingerprint</option><option value="fingerprint_only">Fingerprint only</option><option value="face_only">Face only</option></select></label><div className="formgrid2"><label className="field">Face input<select value={settings.face_capture_source} onChange={e=>update("face_capture_source",e.target.value)}><option value="KIOSK">Kiosk · OV3660</option><option value="PC">PC camera</option></select></label><label className="field">Fingerprint input<select value={settings.fingerprint_capture_source} onChange={e=>update("fingerprint_capture_source",e.target.value)}><option value="KIOSK">Kiosk · AS608</option><option value="PC">PC reader</option></select></label></div>{!isAdmin&&<div className="device-lock-note"><AlertCircle size={15}/> Attendance Mode is active. Switch to Admin Mode to change these settings.</div>}</div><button className="wifi-expander" onClick={()=>setOpenWifi(prev=>({...prev,[d.device_id]:!prev[d.device_id]}))}><span><Wifi size={17}/>Wi-Fi <b>{online?"Connected":"Disconnected"}</b></span><ChevronDown className={openWifi[d.device_id]?"rotate":""}/></button>{openWifi[d.device_id]&&<div className="wifi-panel"><Input l="Network / SSID" v={ssid} s={setSsid}/><Input l="Password" v={pass} s={setPass} type="password"/><button className="primary" onClick={()=>api.wifi(d.device_id,{ssid,password:pass}).then(()=>msg("Wi-Fi change queued for kiosk.")).catch(e=>msg(e.message))}>Queue Wi-Fi change</button><small className="muted">The ESP32 receives this through its existing config poll and acknowledges the command after applying it.</small></div>}<small className="muted">Last heartbeat: {d.last_seen?formatServerDateTime(d.last_seen):"Never"}</small></section>}) : <section className="panel"><p className="muted">No kiosk has checked in yet.</p></section>}</div></>; }

function SettingsPage({ msg, mode }) { const [s,setS]=useState({attendance_mode:"fingerprint_only",telegram_enabled:"false",telegram_bot_token:"",telegram_chat_id:""}); const [busy,setBusy]=useState(false); useEffect(()=>{api.settings().then(x=>setS(x.settings)).catch(e=>msg(e.message));},[]); async function save(){setBusy(true);try{await api.saveSettings(s);msg("Settings saved.");}catch(e){msg(e.message);}finally{setBusy(false);}} return <><Title t="Settings" s="Verification behavior, notifications and interface preferences."/><section className="panel settings"><h2>Attendance verification rule</h2><label className="field">Biometric rule<select value={s.attendance_mode} onChange={e=>{if(mode!=="ADMIN"){msg("Attendance Mode is on. Switch the kiosk to Admin Mode to change the biometric rule.");return;}setS({...s,attendance_mode:e.target.value});}}><option value="face_and_fingerprint">Face + fingerprint</option><option value="fingerprint_only">Fingerprint only</option><option value="face_only">Face only</option></select></label><h2>Notifications</h2><p className="muted">Optional Telegram notifications are sent after attendance is recorded.</p><label className="field">Telegram notifications<select value={s.telegram_enabled||"false"} onChange={e=>setS({...s,telegram_enabled:e.target.value})}><option value="false">Disabled</option><option value="true">Enabled</option></select></label><label className="field">Bot token<input value={s.telegram_bot_token||""} onChange={e=>setS({...s,telegram_bot_token:e.target.value})}/></label><label className="field">Chat ID<input value={s.telegram_chat_id||""} onChange={e=>setS({...s,telegram_chat_id:e.target.value})}/></label><div className="buttonrow"><button className="secondary" onClick={()=>api.notificationTest().then(r=>msg(r.detail||"Telegram test sent.")).catch(e=>msg(e.message))}>Test Telegram</button></div><h2>Interface theme</h2><p className="muted">Choose a restrained pastel accent. The same palette adapts automatically for light and dark mode.</p><div className="theme-grid">{PASTELS.map(([id,name,accent,soft])=><button key={id} className={localStorage.sa_palette===id?"theme-swatch selected":"theme-swatch"} onClick={()=>{localStorage.sa_palette=id;document.documentElement.dataset.palette=id;window.location.reload();}}><span style={{background:accent}}/><span style={{background:soft}}/><b>{name}</b></button>)}</div><div className="settings-actions"><button className="secondary" onClick={()=>{localStorage.sa_palette="lavender";window.location.reload();}}>Reset palette</button><button className="primary" disabled={busy} onClick={save}>{busy?"Saving…":"Save settings"}</button></div></section></>; }

function ContinuousFaceCapture({ mode, onAttendance, msg }) {
  const video = useRef(null); const canvas = useRef(null); const streamRef = useRef(null); const timerRef = useRef(null);
  const [state, setState] = useState("Starting camera…"); const [last, setLast] = useState(null); const [running, setRunning] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => { let mounted = true; async function start() { try { const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false }); if (!mounted) { stream.getTracks().forEach(t => t.stop()); return; } streamRef.current = stream; video.current.srcObject = stream; await video.current.play(); setRunning(true); setState("Continuously scanning for faces…"); timerRef.current = setInterval(capture, 1800); } catch (e) { setState("Camera permission is required for PC face attendance."); msg?.(e.message || "Unable to open camera."); } } start(); return () => { mounted = false; if (timerRef.current) clearInterval(timerRef.current); streamRef.current?.getTracks().forEach(t => t.stop()); streamRef.current = null; setRunning(false); }; }, []);
  useEffect(() => { if (mode !== "ATTENDANCE") { if (timerRef.current) clearInterval(timerRef.current); streamRef.current?.getTracks().forEach(t => t.stop()); setRunning(false); } }, [mode]);
  async function capture() { if (!streamRef.current || !video.current?.videoWidth || mode !== "ATTENDANCE") return; const c = canvas.current; c.width = video.current.videoWidth; c.height = video.current.videoHeight; c.getContext("2d").drawImage(video.current, 0, 0, c.width, c.height); try { const r = await api.faceAttendanceCapture(c.toDataURL("image/jpeg", .78)); if (r.mismatch) { setState("Identity mismatch · the two biometric scans must belong to the same student."); return; } if (r.recognized) { const name = `${r.student.student_code} · ${r.student.name}`; setLast({ name, time: new Date().toLocaleTimeString(), duplicate: !!r.duplicate }); setState(r.pending ? `${name} verified by face · waiting for fingerprint…` : (r.duplicate ? `${name} already recorded for this class.` : `${name} marked ${r.attendance?.status || "present"}.`)); if (!r.pending) onAttendance?.(); } else if (r.reason === "no_face") { setState("Camera live · waiting for a face…"); } else { setState("Camera live · face not recognized."); } } catch (e) { if (!/attendance window|source|Attendance Mode/i.test(e.message)) setState(e.message); } }
  return <div className={collapsed ? "capture-window collapsed" : "capture-window"}><div className="capture-head"><div><b>PC Face Attendance</b><small>{running ? "Live · Attendance Mode" : "Stopped"}</small></div><div className="buttonrow"><button className="icon" onClick={() => setCollapsed(!collapsed)}>{collapsed ? <ChevronDown/> : <ChevronDown/>}</button></div></div>{!collapsed && <><video ref={video} className="capture-video" muted playsInline/><canvas ref={canvas} hidden/><div className="capture-status"><span className={running ? "pulse-dot" : ""}></span><span>{state}</span></div>{last && <div className="capture-last"><Check size={15}/><span>{last.name}<small>{last.duplicate ? "Duplicate prevented" : "Attendance captured"} · {last.time}</small></span></div>}<div className="capture-note">The top Attendance/Admin Mode toggle controls this window. Switching to Admin Mode stops PC face capture.</div></>}</div>;
}

function KioskFaceCapture({ msg, deviceId = "KIOSK_01", cameraUrl, biometricRule = "face_and_fingerprint", onAttendance }) {
  const img = useRef(null); const canvas = useRef(null); const timer = useRef(null);
  const [state, setState] = useState(cameraUrl ? "Connecting to kiosk camera…" : "Waiting for kiosk camera heartbeat…");
  const [last, setLast] = useState(null); const [collapsed, setCollapsed] = useState(false);
  const faceEnabled = biometricRule !== "fingerprint_only";
  useEffect(() => {
    if (!cameraUrl || !faceEnabled) { if (timer.current) clearInterval(timer.current); return undefined; }
    let alive = true;
    const capture = async () => {
      try {
        const response = await fetch(`${cameraUrl}?t=${Date.now()}`, { cache: "no-store" });
        if (!response.ok) throw new Error("Kiosk camera frame unavailable");
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const image = new Image();
        image.onload = async () => {
          if (!alive) { URL.revokeObjectURL(url); return; }
          if (img.current) { img.current.src = url; }
          const c = canvas.current; c.width = image.naturalWidth; c.height = image.naturalHeight;
          c.getContext("2d").drawImage(image, 0, 0);
          URL.revokeObjectURL(url);
          try {
            const r = await api.kioskFaceAttendanceCapture(c.toDataURL("image/jpeg", .78), deviceId);
            if (r.mismatch) { setState("Identity mismatch · use the same student for face and fingerprint."); return; }
            if (r.recognized) {
              const name = `${r.student.student_code} · ${r.student.name}`;
              setLast({ name, time: new Date().toLocaleTimeString(), duplicate: !!r.duplicate });
              setState(r.pending ? `${name} verified by face · waiting for fingerprint…` : (r.duplicate ? `${name} already recorded for this class.` : `${name} marked ${r.attendance?.status || "present"}.`));
              if (!r.pending) onAttendance?.();
            } else if (r.reason === "no_face") {
              setState("Kiosk camera live · waiting for a face…");
            } else {
              setState("Kiosk camera live · face not recognized.");
            }
          } catch (e) {
            if (!/attendance window|source|Attendance Mode/i.test(e.message)) setState(e.message);
          }
        };
        image.onerror = () => { URL.revokeObjectURL(url); setState("Kiosk camera frame decode failed."); };
        image.src = url;
      } catch (e) { setState(e.message || "Unable to reach kiosk camera."); }
    };
    capture(); timer.current = setInterval(capture, 1800);
    return () => { alive = false; if (timer.current) clearInterval(timer.current); };
  }, [cameraUrl, deviceId, faceEnabled]);
  return <div className={collapsed ? "capture-window collapsed" : "capture-window"}>
    <div className="capture-head"><div><b>Kiosk Face Attendance</b><small>{cameraUrl && faceEnabled ? "Live · ESP32-S3 Kiosk Camera" : faceEnabled ? "Waiting for kiosk camera" : "Face capture disabled by biometric rule"}</small></div><div className="buttonrow"><button className="icon" onClick={() => setCollapsed(!collapsed)}>{collapsed ? <ChevronDown/> : <ChevronDown/>}</button></div></div>
    {!collapsed && <><div className="capture-video kiosk-camera-frame">{cameraUrl && faceEnabled ? <img ref={img} alt="ESP32-S3 kiosk camera" /> : <div className="kiosk-camera-placeholder"><Camera size={34}/><b>{faceEnabled ? "Kiosk camera" : "Face capture disabled"}</b><span>{faceEnabled ? "Waiting for the physical camera heartbeat." : "Select Face only or Face + fingerprint."}</span></div>}</div><canvas ref={canvas} hidden/><div className="capture-status"><span className={cameraUrl && faceEnabled ? "pulse-dot" : ""}></span><span>{state}</span></div>{last && <div className="capture-last"><Check size={15}/><span>{last.name}<small>{last.duplicate ? "Duplicate prevented" : "Attendance captured"} · {last.time}</small></span></div>}<div className="capture-note">This window uses the physical ESP32-S3 camera. It never opens the PC webcam. The top Attendance/Admin Mode toggle stops the capture pipeline.</div></>}
  </div>;
}

function Input({ l, v, s, type = "text" }) { return <label className="field">{l}<input type={type} value={v ?? ""} onChange={e => s(e.target.value)}/></label>; }
function Modal({ t, close, children }) { return <div className="modalbg"><div className="modal"><div className="modalhead"><h2>{t}</h2><button className="icon" onClick={close}><X/></button></div>{children}</div></div>; }
function Table({ h, r }) { return <div className="tablewrap"><table><thead><tr>{h.map(x => <th key={x}>{x}</th>)}</tr></thead><tbody>{r.length ? r.map((row, i) => <tr key={i}>{row.map((c, j) => <td key={j}>{c}</td>)}</tr>) : <tr><td colSpan={h.length}><div className="empty">No records yet.</div></td></tr>}</tbody></table></div>; }

createRoot(document.getElementById("root")).render(<App/>);
