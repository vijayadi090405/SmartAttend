#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Adafruit_Fingerprint.h>
#include <esp_camera.h>

#define RED_LED     27
#define GREEN_LED   14
#define BLUE_LED    12
#define BUZZER      13
#define OLED_SDA    26
#define OLED_SCL    25
#define FINGER_RX   4
#define FINGER_TX   5

const char* DEVICE_ID = "KIOSK_01";
const char* DISCOVERY = "SMARTATTEND_DISCOVER_V1";
const char* KEY = "REPLACE_WITH_SAME_KIOSK_API_KEY_AS_BACKEND";
const uint16_t DISCOVERY_PORT = 4210;

const char* SETUP_AP_SSID = "SmartAttend-Kiosk";
const char* SETUP_AP_PASSWORD = "CHANGE_THIS_SETUP_PASSWORD";
const IPAddress SETUP_IP(192, 168, 4, 1);

Preferences prefs;
WiFiUDP udp;
WebServer setupServer(80);
bool cameraReady = false;

Adafruit_SSD1306 display(128, 64, &Wire, -1);
HardwareSerial FingerSerial(1);
Adafruit_Fingerprint finger(&FingerSerial);

String backend = "";
bool admin = false;
bool setupMode = false;
bool fingerprintEnrollmentInProgress = false;
bool fingerprintTestInProgress = false;

bool attendanceMode = true;
String faceCaptureSource = "PC";
String fingerprintCaptureSource = "KIOSK";
String attendanceBiometricRule = "fingerprint_only";
unsigned long lastCameraServerStart = 0;

unsigned long lastDiscovery = 0;
unsigned long lastHeartbeat = 0;
unsigned long lastConfig = 0;
const unsigned long CONFIG_POLL_INTERVAL = 500;
const unsigned long WIFI_RETRY_WINDOW_MS = 5000;

void ledsOff() {
  digitalWrite(RED_LED, LOW);
  digitalWrite(GREEN_LED, LOW);
  digitalWrite(BLUE_LED, LOW);
}

void blue() {
  ledsOff();
  digitalWrite(BLUE_LED, HIGH);
}

void green() {
  ledsOff();
  digitalWrite(GREEN_LED, HIGH);
}

void red() {
  ledsOff();
  digitalWrite(RED_LED, HIGH);
}

void adminLeds() {
  digitalWrite(RED_LED, HIGH);
  digitalWrite(GREEN_LED, HIGH);
  digitalWrite(BLUE_LED, HIGH);
}

void screen(const char* a, const char* b = "", const char* c = "");

void screen(const char* a, const char* b, const char* c) {
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);

  display.setTextSize(1);
  display.setCursor(0, 0);
  display.print(attendanceMode ? "ATTENDANCE" : "ADMIN MODE");

  display.setCursor(88, 0);

  if (WiFi.status() == WL_CONNECTED) {
    int bars = min(
      3,
      max(
        1,
        WiFi.RSSI() > -55 ? 3 :
        (WiFi.RSSI() > -70 ? 2 : 1)
      )
    );

    display.print("W:");

    for (int i = 0; i < bars; ++i) {
      display.print("|");
    }
  } else {
    display.print("W:OFF");
  }

  display.drawLine(0, 9, 127, 9, SSD1306_WHITE);

  display.setCursor(0, 12);
  display.print("LINK: ");

  if (admin) {
    display.print(
      attendanceMode
        ? "ATTENDANCE"
        : "ADMIN ACCESSED"
    );
  } else if (setupMode) {
    display.print("WIFI SETUP");
  } else {
    display.print("WAITING");
  }

  display.setTextSize(2);
  display.setCursor(0, 28);
  display.println(a);

  display.setTextSize(1);
  display.setCursor(0, 48);
  display.println(b);

  display.setCursor(0, 57);
  display.println(c);

  display.display();
}

void applyOperatingMode(bool attendance) {
  bool changed = (attendanceMode != attendance);
  attendanceMode = attendance;

  if (
    fingerprintEnrollmentInProgress ||
    fingerprintTestInProgress
  ) {
    return;
  }

  if (attendanceMode) {
    blue();

    if (attendanceBiometricRule == "face_only") {
      screen(
        "READY",
        faceCaptureSource == "KIOSK"
          ? "Face kiosk"
          : "Face PC",
        "Face only"
      );
    }

    else if (
      attendanceBiometricRule ==
      "face_and_fingerprint"
    ) {
      if (
        faceCaptureSource == "KIOSK" &&
        fingerprintCaptureSource == "KIOSK"
      ) {
        screen(
          "READY",
          "Face + Finger",
          "Kiosk active"
        );
      }

      else if (
        faceCaptureSource == "KIOSK"
      ) {
        screen(
          "READY",
          "Face kiosk",
          "Fingerprint PC"
        );
      }

      else if (
        fingerprintCaptureSource == "KIOSK"
      ) {
        screen(
          "READY",
          "Face PC + Finger",
          "Kiosk active"
        );
      }

      else {
        screen(
          "READY",
          "Face + Finger PC",
          "Attendance Mode"
        );
      }
    }

    else if (
      fingerprintCaptureSource == "KIOSK"
    ) {
      screen(
        "READY",
        "Scan fingerprint",
        "Fingerprint only"
      );
    }

    else {
      screen(
        "READY",
        "PC fingerprint",
        "Fingerprint only"
      );
    }

    if (changed) {
      Serial.println(
        "[Mode] ATTENDANCE MODE - BLUE LED"
      );
    }
  }

  else {
    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Admin Mode"
    );

    if (changed) {
      Serial.println(
        "[Mode] ADMIN MODE - ALL LEDs ON"
      );
    }
  }
}

void beep(int ms) {
  digitalWrite(BUZZER, HIGH);
  delay(ms);
  digitalWrite(BUZZER, LOW);
}

void saveWifi(
  const String& ssid,
  const String& pass
) {
  prefs.begin("wifi", false);

  prefs.putString(
    "ssid",
    ssid
  );

  prefs.putString(
    "pass",
    pass
  );

  prefs.end();
}

bool hasSavedWifi() {
  prefs.begin(
    "wifi",
    true
  );

  String ssid =
    prefs.getString(
      "ssid",
      ""
    );

  prefs.end();

  return ssid.length() > 0;
}

bool connectSaved() {
  prefs.begin(
    "wifi",
    true
  );

  String ssid =
    prefs.getString(
      "ssid",
      ""
    );

  String pass =
    prefs.getString(
      "pass",
      ""
    );

  prefs.end();

  if (!ssid.length()) {
    return false;
  }

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(
    ssid.c_str(),
    pass.c_str()
  );

  Serial.print(
    "Connecting to WiFi: "
  );

  Serial.println(ssid);

  for (
    int i = 0;
    i < 30 &&
    WiFi.status() != WL_CONNECTED;
    i++
  ) {
    delay(500);
    Serial.print(".");
  }

  Serial.println();

  if (
    WiFi.status() ==
    WL_CONNECTED
  ) {
    Serial.print(
      "WiFi connected. IP: "
    );

    Serial.println(
      WiFi.localIP()
    );

    return true;
  }

  Serial.println(
    "WiFi connection failed."
  );

  return false;
}

String htmlEscape(
  const String& value
) {
  String s = value;

  s.replace(
    "&",
    "&amp;"
  );

  s.replace(
    "<",
    "&lt;"
  );

  s.replace(
    ">",
    "&gt;"
  );

  s.replace(
    "\"",
    "&quot;"
  );

  s.replace(
    "'",
    "&#39;"
  );

  return s;
}

void setupPage() {
  int n =
    WiFi.scanNetworks();

  String options;

  if (n <= 0) {
    options =
      "<option value=\"\">"
      "No networks found - enter manually"
      "</option>";
  }

  else {
    for (int i = 0; i < n; i++) {
      String ssid =
        WiFi.SSID(i);

      if (!ssid.length()) {
        continue;
      }

      options +=
        "<option value=\"" +
        htmlEscape(ssid) +
        "\">";

      options +=
        htmlEscape(ssid);

      options += " (";
      options +=
        String(WiFi.RSSI(i));
      options +=
        " dBm)</option>";
    }
  }

  WiFi.scanDelete();

  String page = R"rawliteral(
<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SmartAttend Kiosk Setup</title>

<style>
*{box-sizing:border-box}

body{
  margin:0;
  background:#f2f3f3;
  color:#202326;
  font-family:Arial,Helvetica,sans-serif
}

.wrap{
  max-width:520px;
  margin:50px auto;
  padding:20px
}

.card{
  background:#fff;
  border:1px solid #d9dddf;
  padding:28px
}

h1{
  margin:0 0 6px;
  font-size:26px
}

p{
  color:#697075;
  line-height:1.5
}

label{
  display:block;
  margin:18px 0 7px;
  font-size:13px;
  font-weight:600
}

input,select{
  width:100%;
  padding:12px;
  border:1px solid #cbd0d2;
  background:#fff;
  font-size:14px
}

button{
  width:100%;
  padding:12px;
  border:1px solid #202326;
  background:#202326;
  color:white;
  font-size:14px;
  margin-top:18px;
  cursor:pointer
}

.note{
  border:1px solid #d9dddf;
  background:#f7f8f8;
  padding:12px;
  font-size:13px;
  margin:18px 0
}

.logo{
  font-weight:700;
  margin-bottom:28px
}

small{
  color:#70777b
}
</style>
</head>

<body>
<div class="wrap">
<div class="card">

<div class="logo">
SMARTATTEND · KIOSK SETUP
</div>

<h1>Connect kiosk</h1>

<p>
Choose the Wi-Fi network that the SmartAttend kiosk should use.
</p>

<div class="note">
<strong>Setup network</strong><br>
SmartAttend-Kiosk<br>
Password: hehehehe<br>
Setup address: 192.168.4.1
</div>

<form method="POST" action="/save">

<label>Wi-Fi network</label>

<select
  name="ssid"
  onchange="manual.value=this.value"
>
)rawliteral";

  page += options;

  page += R"rawliteral(
</select>

<label>Wi-Fi name</label>

<input
  id="manual"
  name="manual"
  placeholder="Enter SSID manually"
>

<label>Wi-Fi password</label>

<input
  type="password"
  name="password"
  placeholder="Wi-Fi password"
>

<button type="submit">
Save and connect
</button>

</form>

<p>
<small>
The kiosk will restart after saving and connect to the selected network.
</small>
</p>

</div>
</div>
</body>
</html>
)rawliteral";

  setupServer.send(
    200,
    "text/html",
    page
  );
}

void setupSave() {
  String ssid =
    setupServer.arg(
      "manual"
    );

  String selected =
    setupServer.arg(
      "ssid"
    );

  String password =
    setupServer.arg(
      "password"
    );

  if (ssid.length() == 0) {
    ssid = selected;
  }

  if (ssid.length() == 0) {
    setupServer.send(
      400,
      "text/html",
      "<h2>SSID required</h2>"
      "<p>Go back and select or enter a Wi-Fi network.</p>"
    );

    return;
  }

  saveWifi(
    ssid,
    password
  );

  String page =
    "<!doctype html>"
    "<html>"
    "<head>"
    "<meta name='viewport' content='width=device-width'>"
    "<title>SmartAttend</title>"
    "</head>"
    "<body style='font-family:Arial;padding:30px'>"
    "<h2>Wi-Fi saved</h2>"
    "<p>The kiosk is restarting and will connect to:</p><b>" +
    htmlEscape(ssid) +
    "</b>"
    "<p>You can close this page.</p>"
    "</body>"
    "</html>";

  setupServer.send(
    200,
    "text/html",
    page
  );

  delay(1200);

  ESP.restart();
}


// --------------------------------------------------
// ESP32 DEVKIT V1 OV3660 CAMERA
// --------------------------------------------------
//
// Locked pins:
//
// RED LED       = GPIO27
// GREEN LED     = GPIO14
// BLUE LED      = GPIO12
// BUZZER        = GPIO13
// OLED SDA      = GPIO26
// OLED SCL      = GPIO25
// AS608 RX      = GPIO4
// AS608 TX      = GPIO5
//
// Camera pins are mapped only to GPIOs available on
// the classic ESP32 DevKit V1.
//
// GPIO34, 35, 36 and 39 are input-only and are therefore
// suitable for OV3660 data inputs.
//
// GPIO15 is used for PCLK because the DevKit V1 does not
// have enough completely non-strapping GPIOs for the full
// parallel camera bus after the requested pins are locked.
//
// --------------------------------------------------

#define CAM_PWDN_GPIO_NUM   -1
#define CAM_RESET_GPIO_NUM  -1

#define CAM_XCLK_GPIO_NUM   23
#define CAM_SIOD_GPIO_NUM   21
#define CAM_SIOC_GPIO_NUM   22

#define CAM_D7_GPIO_NUM     32
#define CAM_D6_GPIO_NUM     33
#define CAM_D5_GPIO_NUM     34
#define CAM_D4_GPIO_NUM     35
#define CAM_D3_GPIO_NUM     36
#define CAM_D2_GPIO_NUM     39
#define CAM_D1_GPIO_NUM     19
#define CAM_D0_GPIO_NUM     18

#define CAM_VSYNC_GPIO_NUM  17
#define CAM_HREF_GPIO_NUM   16
#define CAM_PCLK_GPIO_NUM   15


bool initCamera() {
  camera_config_t config;

  memset(
    &config,
    0,
    sizeof(config)
  );

  config.ledc_channel =
    LEDC_CHANNEL_0;

  config.ledc_timer =
    LEDC_TIMER_0;

  config.pin_d0 =
    CAM_D0_GPIO_NUM;

  config.pin_d1 =
    CAM_D1_GPIO_NUM;

  config.pin_d2 =
    CAM_D2_GPIO_NUM;

  config.pin_d3 =
    CAM_D3_GPIO_NUM;

  config.pin_d4 =
    CAM_D4_GPIO_NUM;

  config.pin_d5 =
    CAM_D5_GPIO_NUM;

  config.pin_d6 =
    CAM_D6_GPIO_NUM;

  config.pin_d7 =
    CAM_D7_GPIO_NUM;

  config.pin_xclk =
    CAM_XCLK_GPIO_NUM;

  config.pin_pclk =
    CAM_PCLK_GPIO_NUM;

  config.pin_vsync =
    CAM_VSYNC_GPIO_NUM;

  config.pin_href =
    CAM_HREF_GPIO_NUM;

  config.pin_sccb_sda =
    CAM_SIOD_GPIO_NUM;

  config.pin_sccb_scl =
    CAM_SIOC_GPIO_NUM;

  config.pin_pwdn =
    CAM_PWDN_GPIO_NUM;

  config.pin_reset =
    CAM_RESET_GPIO_NUM;

  config.xclk_freq_hz =
    20000000;

  config.pixel_format =
    PIXFORMAT_JPEG;

  config.frame_size =
    FRAMESIZE_QVGA;

  config.jpeg_quality =
    12;

  config.fb_count =
    psramFound()
      ? 2
      : 1;

  config.grab_mode =
    CAMERA_GRAB_LATEST;

  esp_err_t err =
    esp_camera_init(
      &config
    );

  if (err != ESP_OK) {
    Serial.printf(
      "[Camera] init failed: 0x%X\n",
      err
    );

    cameraReady = false;

    return false;
  }

  sensor_t* sensor =
    esp_camera_sensor_get();

  if (sensor) {
    sensor->set_framesize(
      sensor,
      FRAMESIZE_QVGA
    );

    sensor->set_quality(
      sensor,
      12
    );
  }

  cameraReady = true;

  Serial.println(
    "[Camera] OV3660 initialized"
  );

  return true;
}

void handleCameraFrame() {
  if (!cameraReady) {
    setupServer.send(
      503,
      "text/plain",
      "Camera not initialized"
    );

    return;
  }

  camera_fb_t* fb =
    esp_camera_fb_get();

  if (!fb) {
    setupServer.send(
      503,
      "text/plain",
      "Camera frame unavailable"
    );

    return;
  }

  setupServer.sendHeader(
    "Access-Control-Allow-Origin",
    "*"
  );

  setupServer.sendHeader(
    "Cache-Control",
    "no-store, no-cache, must-revalidate, max-age=0"
  );

  setupServer.setContentLength(
    fb->len
  );

  setupServer.send(
    200,
    "image/jpeg",
    ""
  );

  setupServer.sendContent(
    (const char*)fb->buf,
    fb->len
  );

  esp_camera_fb_return(
    fb
  );
}

void registerNormalCameraRoutes() {
  setupServer.on(
    "/frame",
    HTTP_GET,
    handleCameraFrame
  );

  setupServer.on(
    "/camera",
    HTTP_GET,
    []() {
      setupServer.sendHeader(
        "Access-Control-Allow-Origin",
        "*"
      );

      setupServer.send(
        200,
        "text/plain",
        cameraReady
          ? "SmartAttend OV3660 camera online. Use /frame for JPEG frames."
          : "SmartAttend camera unavailable."
      );
    }
  );

  setupServer.onNotFound(
    []() {
      setupServer.send(
        404,
        "text/plain",
        "SmartAttend kiosk endpoint not found"
      );
    }
  );

  setupServer.begin();

  lastCameraServerStart =
    millis();

  Serial.println(
    "[Camera] HTTP server ready: /frame"
  );
}

void startSetupPortal() {
  setupMode = true;
  admin = false;
  backend = "";

  WiFi.disconnect(
    true,
    true
  );

  delay(300);

  WiFi.mode(
    WIFI_AP_STA
  );

  WiFi.softAPConfig(
    SETUP_IP,
    SETUP_IP,
    IPAddress(
      255,
      255,
      255,
      0
    )
  );

  bool started =
    WiFi.softAP(
      SETUP_AP_SSID,
      SETUP_AP_PASSWORD
    );

  Serial.println();
  Serial.println(
    "=============================="
  );

  Serial.println(
    " SMARTATTEND WIFI SETUP"
  );

  Serial.println(
    "=============================="
  );

  if (started) {
    Serial.print(
      "AP SSID: "
    );

    Serial.println(
      SETUP_AP_SSID
    );

    Serial.print(
      "AP PASSWORD: "
    );

    Serial.println(
      SETUP_AP_PASSWORD
    );

    Serial.print(
      "SETUP URL: http://"
    );

    Serial.println(
      SETUP_IP
    );
  }

  else {
    Serial.println(
      "Failed to start setup AP."
    );
  }

  screen(
    "WIFI SETUP",
    "Connect to AP",
    "192.168.4.1"
  );

  setupServer.on(
    "/",
    HTTP_GET,
    setupPage
  );

  setupServer.on(
    "/save",
    HTTP_POST,
    setupSave
  );

  setupServer.on(
    "/frame",
    HTTP_GET,
    handleCameraFrame
  );

  setupServer.onNotFound(
    []() {
      setupServer.sendHeader(
        "Location",
        "http://192.168.4.1/",
        true
      );

      setupServer.send(
        302,
        "text/plain",
        ""
      );
    }
  );

  setupServer.begin();
}

bool discover() {
  if (
    WiFi.status() !=
    WL_CONNECTED
  ) {
    return false;
  }

  udp.beginPacket(
    IPAddress(
      255,
      255,
      255,
      255
    ),
    DISCOVERY_PORT
  );

  udp.write(
    (uint8_t*)DISCOVERY,
    strlen(DISCOVERY)
  );

  udp.endPacket();

  unsigned long start =
    millis();

  while (
    millis() - start <
    1200
  ) {
    int n =
      udp.parsePacket();

    if (n) {
      char buffer[128];

      int len =
        udp.read(
          buffer,
          127
        );

      buffer[len] =
        '\0';

      String response =
        buffer;

      if (
        response.startsWith(
          "SMARTATTEND_BACKEND_V1|"
        )
      ) {
        int first =
          response.indexOf(
            '|'
          );

        int second =
          response.indexOf(
            '|',
            first + 1
          );

        if (
          first >= 0 &&
          second > first
        ) {
          String ip =
            response.substring(
              first + 1,
              second
            );

          String port =
            response.substring(
              second + 1
            );

          backend =
            "http://" +
            ip +
            ":" +
            port;

          admin = true;

          Serial.print(
            "Backend discovered: "
          );

          Serial.println(
            backend
          );

          return true;
        }
      }
    }

    delay(10);
  }

  admin = false;

  return false;
}

bool post(
  const String& path,
  const String& body,
  String& out
) {
  if (
    !admin ||
    backend.length() == 0
  ) {
    return false;
  }

  HTTPClient http;

  http.begin(
    backend + path
  );

  http.addHeader(
    "Content-Type",
    "application/json"
  );

  http.addHeader(
    "X-Kiosk-Key",
    KEY
  );

  int code =
    http.POST(
      body
    );

  if (code > 0) {
    out =
      http.getString();
  }

  http.end();

  if (
    code < 200 ||
    code >= 300
  ) {
    admin = false;
    return false;
  }

  return true;
}

void heartbeat() {
  String response;

  String body =
    String("{\"device_id\":\"") +
    DEVICE_ID +
    "\"}";

  if (
    !post(
      "/api/kiosk/heartbeat",
      body,
      response
    )
  ) {
    return;
  }

  int modePos =
    response.indexOf(
      "\"mode\":\""
    );

  if (modePos >= 0) {
    int modeStart =
      modePos +
      strlen(
        "\"mode\":\""
      );

    int modeEnd =
      response.indexOf(
        '"',
        modeStart
      );

    if (
      modeEnd >
      modeStart
    ) {
      String mode =
        response.substring(
          modeStart,
          modeEnd
        );

      Serial.print(
        "[Heartbeat] Backend mode: "
      );

      Serial.println(
        mode
      );

      if (mode == "ADMIN") {
        applyOperatingMode(
          false
        );
      }

      else if (
        mode == "ATTENDANCE"
      ) {
        applyOperatingMode(
          true
        );
      }
    }
  }
}

void postFingerprintEnrollmentResult(
  int studentId,
  int fingerprintId,
  bool enrolled,
  const String& details
) {
  String body =
    String("{\"device_id\":\"") +
    DEVICE_ID +
    "\",\"student_id\":" +
    String(studentId) +
    ",\"fingerprint_id\":" +
    String(fingerprintId) +
    ",\"enrolled\":" +
    (
      enrolled
        ? "true"
        : "false"
    ) +
    ",\"details\":\"" +
    details +
    "\"}";

  String response;

  bool posted =
    post(
      "/api/kiosk/enrollment/complete",
      body,
      response
    );

  Serial.print(
    "[Enrollment] Completion POST: "
  );

  Serial.println(
    posted
      ? "OK"
      : "FAILED"
  );

  if (response.length()) {
    Serial.print(
      "[Enrollment] Backend: "
    );

    Serial.println(
      response
    );
  }
}

const char* fingerprintErrorName(
  uint8_t code
) {
  switch (code) {
    case FINGERPRINT_OK:
      return "OK";

    case FINGERPRINT_PACKETRECIEVEERR:
      return "Packet receive error";

    case FINGERPRINT_NOFINGER:
      return "No finger";

    case FINGERPRINT_IMAGEFAIL:
      return "Image fail";

    case FINGERPRINT_IMAGEMESS:
      return "Image too messy";

    case FINGERPRINT_FEATUREFAIL:
      return "Feature extraction failed";

    case FINGERPRINT_INVALIDIMAGE:
      return "Invalid image";

    case FINGERPRINT_ENROLLMISMATCH:
      return "Finger mismatch";

    case FINGERPRINT_BADLOCATION:
      return "Bad template location";

    case FINGERPRINT_FLASHERR:
      return "Sensor flash error";

    case FINGERPRINT_NOTFOUND:
      return "Template not found";

    default:
      return "Sensor error";
  }
}

bool waitForFinger(
  const char* title,
  const char* subtitle,
  unsigned long timeoutMs,
  String* diagnostic = nullptr
) {
  unsigned long start =
    millis();

  screen(
    title,
    subtitle
  );

  while (
    millis() - start <
    timeoutMs
  ) {
    uint8_t result =
      finger.getImage();

    if (
      result ==
      FINGERPRINT_OK
    ) {
      return true;
    }

    if (
      result !=
      FINGERPRINT_NOFINGER
    ) {
      if (diagnostic) {
        *diagnostic =
          fingerprintErrorName(
            result
          );
      }

      Serial.print(
        "[Fingerprint] getImage error: "
      );

      Serial.print(
        result
      );

      Serial.print(
        " - "
      );

      Serial.println(
        fingerprintErrorName(
          result
        )
      );

      return false;
    }

    delay(80);
  }

  if (diagnostic) {
    *diagnostic =
      "Timed out waiting for finger";
  }

  return false;
}

bool waitForFingerRemoval(
  unsigned long timeoutMs
) {
  unsigned long start =
    millis();

  screen(
    "REMOVE",
    "Finger..."
  );

  while (
    millis() - start <
    timeoutMs
  ) {
    uint8_t result =
      finger.getImage();

    if (
      result ==
      FINGERPRINT_NOFINGER
    ) {
      return true;
    }

    delay(80);
  }

  return false;
}

void runFingerprintEnrollment(
  int studentId,
  int fingerprintId,
  const String& studentCode
) {
  fingerprintEnrollmentInProgress =
    true;

  blue();

  Serial.println();
  Serial.println(
    "=============================="
  );

  Serial.println(
    " FINGERPRINT ENROLLMENT"
  );

  Serial.println(
    "=============================="
  );

  Serial.print(
    "Student: "
  );

  Serial.println(
    studentCode
  );

  Serial.print(
    "Template ID: "
  );

  Serial.println(
    fingerprintId
  );

  bool success =
    false;

  String failure =
    "Enrollment failed";

  String diagnostic;

  if (
    !waitForFinger(
      "PLACE",
      studentCode.c_str(),
      30000,
      &diagnostic
    )
  ) {
    failure =
      diagnostic.length()
        ? diagnostic
        : "First scan timeout";
  }

  else {
    uint8_t imageResult =
      finger.image2Tz(1);

    if (
      imageResult !=
      FINGERPRINT_OK
    ) {
      failure =
        String(
          "First image failed: "
        ) +
        fingerprintErrorName(
          imageResult
        );

      Serial.printf(
        "[Fingerprint] image2Tz(1) = %u (%s)\n",
        imageResult,
        fingerprintErrorName(
          imageResult
        )
      );
    }

    else {
      uint8_t searchResult =
        finger.fingerFastSearch();

      if (
        searchResult ==
        FINGERPRINT_OK
      ) {
        failure =
          String(
            "Finger already enrolled at ID "
          ) +
          String(
            finger.fingerID
          );

        Serial.println(
          "[Fingerprint] Duplicate finger detected; refusing duplicate enrollment."
        );
      }

      else if (
        searchResult !=
        FINGERPRINT_NOTFOUND
      ) {
        Serial.printf(
          "[Fingerprint] Duplicate check error: %u (%s)\n",
          searchResult,
          fingerprintErrorName(
            searchResult
          )
        );

        failure =
          String(
            "Duplicate check failed: "
          ) +
          fingerprintErrorName(
            searchResult
          );
      }

      else if (
        !waitForFingerRemoval(
          10000
        )
      ) {
        failure =
          "Remove finger timeout";
      }

      else if (
        !waitForFinger(
          "PLACE AGAIN",
          studentCode.c_str(),
          30000,
          &diagnostic
        )
      ) {
        failure =
          diagnostic.length()
            ? diagnostic
            : "Second scan timeout";
      }

      else {
        imageResult =
          finger.image2Tz(2);

        if (
          imageResult !=
          FINGERPRINT_OK
        ) {
          failure =
            String(
              "Second image failed: "
            ) +
            fingerprintErrorName(
              imageResult
            );

          Serial.printf(
            "[Fingerprint] image2Tz(2) = %u (%s)\n",
            imageResult,
            fingerprintErrorName(
              imageResult
            )
          );
        }

        else {
          uint8_t modelResult =
            finger.createModel();

          if (
            modelResult !=
            FINGERPRINT_OK
          ) {
            failure =
              String(
                "Finger mismatch: "
              ) +
              fingerprintErrorName(
                modelResult
              );

            Serial.printf(
              "[Fingerprint] createModel = %u (%s)\n",
              modelResult,
              fingerprintErrorName(
                modelResult
              )
            );
          }

          else {
            uint8_t storeResult =
              finger.storeModel(
                fingerprintId
              );

            if (
              storeResult !=
              FINGERPRINT_OK
            ) {
              failure =
                String(
                  "Sensor storage failed: "
                ) +
                fingerprintErrorName(
                  storeResult
                );

              Serial.printf(
                "[Fingerprint] storeModel(%d) = %u (%s)\n",
                fingerprintId,
                storeResult,
                fingerprintErrorName(
                  storeResult
                )
              );
            }

            else {
              success =
                true;
            }
          }
        }
      }
    }
  }

  if (success) {
    green();

    screen(
      "ENROLLED",
      studentCode.c_str(),
      "Fingerprint saved"
    );

    beep(100);

    delay(100);

    beep(100);

    postFingerprintEnrollmentResult(
      studentId,
      fingerprintId,
      true,
      "Fingerprint stored successfully"
    );

    delay(1800);

    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Enrollment complete"
    );
  }

  else {
    red();

    screen(
      "FAILED",
      "Enrollment",
      failure.c_str()
    );

    beep(500);

    postFingerprintEnrollmentResult(
      studentId,
      fingerprintId,
      false,
      failure
    );

    delay(1800);

    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Enrollment complete"
    );
  }

  fingerprintEnrollmentInProgress =
    false;
}

void postFingerprintTestAck() {
  String response;

  post(
    "/api/kiosk/fingerprint-test/ack",
    String(
      "{\"device_id\":\""
    ) +
    DEVICE_ID +
    "\"}",
    response
  );
}

void runAdminFingerprintVerification() {
  fingerprintTestInProgress =
    true;

  blue();

  Serial.println(
    "[Admin Test] Waiting for fingerprint..."
  );

  screen(
    "VERIFY",
    "PLACE FINGER",
    "ADMIN TEST"
  );

  bool finished =
    false;

  unsigned long start =
    millis();

  while (
    millis() - start <
    30000
  ) {
    uint8_t result =
      finger.getImage();

    if (
      result ==
      FINGERPRINT_OK
    ) {
      finished =
        true;

      break;
    }

    if (
      result !=
      FINGERPRINT_NOFINGER
    ) {
      break;
    }

    delay(80);
  }

  if (!finished) {
    red();

    screen(
      "FAILED",
      "TIMEOUT",
      "ADMIN TEST"
    );

    beep(400);

    postFingerprintTestAck();

    delay(1200);

    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Admin accessed"
    );

    fingerprintTestInProgress =
      false;

    return;
  }

  screen(
    "SCANNING",
    "Finger...",
    "ADMIN TEST"
  );

  if (
    finger.image2Tz() !=
    FINGERPRINT_OK
  ) {
    red();

    screen(
      "FAILED",
      "TRY AGAIN",
      "ADMIN TEST"
    );

    beep(400);

    postFingerprintTestAck();

    delay(1200);

    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Admin accessed"
    );

    fingerprintTestInProgress =
      false;

    return;
  }

  if (
    finger.fingerFastSearch() !=
    FINGERPRINT_OK
  ) {
    red();

    screen(
      "FAILED",
      "NOT FOUND",
      "ADMIN TEST"
    );

    beep(500);

    postFingerprintTestAck();

    delay(1400);

    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Admin accessed"
    );

    fingerprintTestInProgress =
      false;

    return;
  }

  String body =
    String(
      "{\"device_id\":\""
    ) +
    DEVICE_ID +
    "\",\"fingerprint_id\":" +
    String(
      finger.fingerID
    ) +
    "}";

  String response;

  if (
    !post(
      "/api/kiosk/verify/fingerprint",
      body,
      response
    )
  ) {
    red();

    screen(
      "SERVER",
      "ERROR",
      "ADMIN TEST"
    );

    beep(500);

    postFingerprintTestAck();

    delay(1200);

    adminLeds();

    screen(
      "STANDBY",
      "Admin only",
      "Admin accessed"
    );

    fingerprintTestInProgress =
      false;

    return;
  }

  if (
    response.indexOf(
      "\"recognized\":true"
    ) >= 0
  ) {
    green();

    screen(
      "VERIFIED",
      "Fingerprint",
      "ADMIN TEST"
    );

    beep(100);

    delay(100);

    beep(100);
  }

  else {
    red();

    screen(
      "FAILED",
      "NOT REGISTERED",
      "ADMIN TEST"
    );

    beep(500);
  }

  postFingerprintTestAck();

  delay(1500);

  adminLeds();

  screen(
    "STANDBY",
    "Admin only",
    "Admin accessed"
  );

  fingerprintTestInProgress =
    false;
}

bool claimEnrollment(
  String& response
) {
  HTTPClient http;

  http.begin(
    backend +
    "/api/kiosk/enrollment/claim"
  );

  http.addHeader(
    "Content-Type",
    "application/json"
  );

  http.addHeader(
    "X-Kiosk-Key",
    KEY
  );

  int code =
    http.POST(
      String(
        "{\"device_id\":\""
      ) +
      DEVICE_ID +
      "\"}"
    );

  if (code <= 0) {
    http.end();
    return false;
  }

  response =
    http.getString();

  Serial.print(
    "[Enrollment] Claim HTTP status: "
  );

  Serial.println(
    code
  );

  Serial.print(
    "[Enrollment] Claim response: "
  );

  Serial.println(
    response
  );

  http.end();

  return (
    code >= 200 &&
    code < 300 &&
    response.indexOf(
      "\"claimed\":true"
    ) >= 0
  );
}

bool claimFingerprintDelete(
  String& response
) {
  HTTPClient http;

  http.begin(
    backend +
    "/api/kiosk/fingerprint-delete/claim"
  );

  http.addHeader(
    "Content-Type",
    "application/json"
  );

  http.addHeader(
    "X-Kiosk-Key",
    KEY
  );

  int code =
    http.POST(
      String(
        "{\"device_id\":\""
      ) +
      DEVICE_ID +
      "\"}"
    );

  if (code <= 0) {
    http.end();
    return false;
  }

  response =
    http.getString();

  http.end();

  return (
    code >= 200 &&
    code < 300 &&
    response.indexOf(
      "\"claimed\":true"
    ) >= 0
  );
}

void postFingerprintDeleteResult(
  int commandId,
  int fingerprintId,
  bool success,
  const String& details
) {
  String safe =
    details;

  safe.replace(
    "\\",
    "\\\\"
  );

  safe.replace(
    "\"",
    "\\\""
  );

  String body =
    String(
      "{\"device_id\":\""
    ) +
    DEVICE_ID +
    "\",\"command_id\":" +
    String(commandId) +
    ",\"fingerprint_id\":" +
    String(fingerprintId) +
    ",\"success\":" +
    (
      success
        ? "true"
        : "false"
    ) +
    ",\"details\":\"" +
    safe +
    "\"}";

  String response;

  bool posted =
    post(
      "/api/kiosk/fingerprint-delete/complete",
      body,
      response
    );

  Serial.print(
    "[Fingerprint Delete] Completion POST: "
  );

  Serial.println(
    posted
      ? "OK"
      : "FAILED"
  );
}

void runFingerprintDelete(
  int commandId,
  int fingerprintId,
  const String& studentCode
) {
  blue();

  bool wipeAll =
    (
      fingerprintId == 0 &&
      studentCode ==
        "__WIPE_ALL__"
    );

  screen(
    "FINGERPRINT",
    wipeAll
      ? "WIPE ALL"
      : "REMOVE",
    wipeAll
      ? "AS608 database"
      : (
          String("ID ") +
          fingerprintId
        ).c_str()
  );

  delay(250);

  uint8_t result =
    wipeAll
      ? finger.emptyDatabase()
      : finger.deleteModel(
          fingerprintId
        );

  bool success =
    (
      result ==
      FINGERPRINT_OK ||
      (
        !wipeAll &&
        result ==
          FINGERPRINT_NOTFOUND
      )
    );

  String details =
    success
      ? (
          wipeAll
            ? String(
                "All fingerprint templates wiped from AS608"
              )
            : (
                String(
                  "Fingerprint ID "
                ) +
                fingerprintId +
                " removed from AS608"
              )
        )
      : (
          wipeAll
            ? (
                String(
                  "AS608 full database wipe failed: "
                ) +
                fingerprintErrorName(
                  result
                )
              )
            : (
                String(
                  "AS608 delete failed for ID "
                ) +
                fingerprintId +
                ": " +
                fingerprintErrorName(
                  result
                )
              )
        );

  if (success) {
    green();

    screen(
      "DELETED",
      studentCode.c_str(),
      "Fingerprint removed"
    );

    beep(100);

    delay(100);

    beep(100);
  }

  else {
    red();

    screen(
      "DELETE FAILED",
      "Fingerprint",
      fingerprintErrorName(
        result
      )
    );

    beep(500);
  }

  postFingerprintDeleteResult(
    commandId,
    fingerprintId,
    success,
    details
  );

  delay(1400);

  adminLeds();

  screen(
    "STANDBY",
    "Admin only",
    success
      ? "Fingerprint removed"
      : "Delete failed"
  );
}

bool claimFingerprintTest(
  String& response
) {
  HTTPClient http;

  http.begin(
    backend +
    "/api/kiosk/fingerprint-test/claim"
  );

  http.addHeader(
    "Content-Type",
    "application/json"
  );

  http.addHeader(
    "X-Kiosk-Key",
    KEY
  );

  int code =
    http.POST(
      String(
        "{\"device_id\":\""
      ) +
      DEVICE_ID +
      "\"}"
    );

  if (code <= 0) {
    http.end();
    return false;
  }

  response =
    http.getString();

  http.end();

  return (
    code >= 200 &&
    code < 300 &&
    response.indexOf(
      "\"claimed\":true"
    ) >= 0
  );
}

void pollConfig() {
  if (!admin) {
    return;
  }

  if (
    fingerprintEnrollmentInProgress
  ) {
    return;
  }

  HTTPClient http;

  String url =
    backend +
    "/api/kiosk/config?device_id=" +
    DEVICE_ID;

  http.begin(
    url
  );

  http.addHeader(
    "X-Kiosk-Key",
    KEY
  );

  int code =
    http.GET();

  Serial.print(
    "[Config] HTTP status: "
  );

  Serial.println(
    code
  );

  if (code <= 0) {
    http.end();
    return;
  }

  String response =
    http.getString();

  http.end();

  Serial.print(
    "[Config] HTTP body: "
  );

  Serial.println(
    response
  );

  Serial.print(
    "[Config] mode response: "
  );

  int dbgMode =
    response.indexOf(
      "\"mode\""
    );

  if (dbgMode >= 0) {
    int dbgColon =
      response.indexOf(
        ':',
        dbgMode + 6
      );

    int ds =
      dbgColon >= 0
        ? response.indexOf(
            '"',
            dbgColon
          ) + 1
        : -1;

    int de =
      ds > 0
        ? response.indexOf(
            '"',
            ds
          )
        : -1;

    if (
      de > ds &&
      ds > 0
    ) {
      Serial.println(
        response.substring(
          ds,
          de
        )
      );
    }

    else {
      Serial.println(
        "<parse-error>"
      );
    }
  }

  else {
    Serial.println(
      "<missing>"
    );

    Serial.print(
      "[Config] HTTP body: "
    );

    Serial.println(
      response
    );
  }

  bool requestedAttendance =
    attendanceMode;

  int modePos =
    response.indexOf(
      "\"mode\""
    );

  if (modePos >= 0) {
    int modeColon =
      response.indexOf(
        ':',
        modePos + 6
      );

    int modeStart =
      modeColon >= 0
        ? response.indexOf(
            '"',
            modeColon
          )
        : -1;

    if (modeStart >= 0) {
      modeStart++;

      int modeEnd =
        response.indexOf(
          '"',
          modeStart
        );

      if (
        modeEnd > modeStart
      ) {
        String mode =
          response.substring(
            modeStart,
            modeEnd
          );

        Serial.print(
          "[Mode] Backend requested: "
        );

        Serial.println(
          mode
        );

        if (
          mode == "ADMIN"
        ) {
          requestedAttendance =
            false;
        }

        else if (
          mode ==
          "ATTENDANCE"
        ) {
          requestedAttendance =
            true;
        }
      }
    }
  }

  int faceSourcePos =
    response.indexOf(
      "\"face_capture_source\""
    );

  if (faceSourcePos >= 0) {
    int colon =
      response.indexOf(
        ':',
        faceSourcePos
      );

    int q1 =
      colon >= 0
        ? response.indexOf(
            '"',
            colon
          )
        : -1;

    int q2 =
      q1 >= 0
        ? response.indexOf(
            '"',
            q1 + 1
          )
        : -1;

    if (q2 > q1) {
      faceCaptureSource =
        response.substring(
          q1 + 1,
          q2
        );
    }
  }

  int fpSourcePos =
    response.indexOf(
      "\"fingerprint_capture_source\""
    );

  if (fpSourcePos >= 0) {
    int colon =
      response.indexOf(
        ':',
        fpSourcePos
      );

    int q1 =
      colon >= 0
        ? response.indexOf(
            '"',
            colon
          )
        : -1;

    int q2 =
      q1 >= 0
        ? response.indexOf(
            '"',
            q1 + 1
          )
        : -1;

    if (q2 > q1) {
      fingerprintCaptureSource =
        response.substring(
          q1 + 1,
          q2
        );
    }
  }

  Serial.print(
    "[Config] Face capture source: "
  );

  Serial.println(
    faceCaptureSource
  );

  Serial.print(
    "[Config] Fingerprint capture source: "
  );

  Serial.println(
    fingerprintCaptureSource
  );

  int rulePos =
    response.indexOf(
      "\"attendance_mode\""
    );

  if (rulePos >= 0) {
    int colon =
      response.indexOf(
        ':',
        rulePos
      );

    int q1 =
      colon >= 0
        ? response.indexOf(
            '"',
            colon
          )
        : -1;

    int q2 =
      q1 >= 0
        ? response.indexOf(
            '"',
            q1 + 1
          )
        : -1;

    if (q2 > q1) {
      attendanceBiometricRule =
        response.substring(
          q1 + 1,
          q2
        );
    }
  }

  Serial.print(
    "[Config] Biometric rule: "
  );

  Serial.println(
    attendanceBiometricRule
  );

  int evPos =
    response.indexOf(
      "\"display_event\""
    );

  if (evPos >= 0) {
    int msgPos =
      response.indexOf(
        "\"message\":\"",
        evPos
      );

    int codePos =
      response.indexOf(
        "\"student_code\":\"",
        evPos
      );

    if (msgPos >= 0) {
      int ms =
        msgPos +
        strlen(
          "\"message\":\""
        );

      int me =
        response.indexOf(
          '"',
          ms
        );

      String msg =
        me > ms
          ? response.substring(
              ms,
              me
            )
          : "";

      String code = "";

      if (codePos >= 0) {
        int cs =
          codePos +
          strlen(
            "\"student_code\":\""
          );

        int ce =
          response.indexOf(
            '"',
            cs
          );

        if (ce > cs) {
          code =
            response.substring(
              cs,
              ce
            );
        }
      }

      static String lastDisplay =
        "";

      String key =
        msg +
        "|" +
        code;

      if (
        msg.length() &&
        key != lastDisplay
      ) {
        lastDisplay =
          key;

        screen(
          msg.c_str(),
          code.c_str(),
          "Biometric result"
        );

        delay(250);
      }
    }
  }

  applyOperatingMode(
    requestedAttendance
  );

  if (
    !attendanceMode &&
    !fingerprintTestInProgress &&
    response.indexOf(
      "\"has_fingerprint_test\":true"
    ) >= 0
  ) {
    String claimed;

    if (
      claimFingerprintTest(
        claimed
      )
    ) {
      Serial.println(
        "[Admin Test] COMMAND CLAIMED - PLACE FINGER"
      );

      runAdminFingerprintVerification();

      return;
    }
  }

  if (
    !attendanceMode &&
    !fingerprintEnrollmentInProgress &&
    response.indexOf(
      "\"has_fingerprint_delete_command\":true"
    ) >= 0
  ) {
    String claimed;

    if (
      !claimFingerprintDelete(
        claimed
      )
    ) {
      Serial.println(
        "[Fingerprint Delete] Claim failed. Retrying on next config poll."
      );

      return;
    }

    int commandIdPos =
      claimed.indexOf(
        "\"command_id\":"
      );

    int fingerprintIdPos =
      claimed.indexOf(
        "\"fingerprint_id\":"
      );

    int studentCodePos =
      claimed.indexOf(
        "\"student_code\":\""
      );

    int commandId =
      0;

    int fingerprintId =
      0;

    if (commandIdPos >= 0) {
      int st =
        commandIdPos +
        strlen(
          "\"command_id\":"
        );

      int en =
        claimed.indexOf(
          ',',
          st
        );

      if (en < 0) {
        en =
          claimed.indexOf(
            '}',
            st
          );
      }

      if (en > st) {
        commandId =
          claimed.substring(
            st,
            en
          ).toInt();
      }
    }

    if (fingerprintIdPos >= 0) {
      int st =
        fingerprintIdPos +
        strlen(
          "\"fingerprint_id\":"
        );

      int en =
        claimed.indexOf(
          ',',
          st
        );

      if (en < 0) {
        en =
          claimed.indexOf(
            '}',
            st
          );
      }

      if (en > st) {
        fingerprintId =
          claimed.substring(
            st,
            en
          ).toInt();
      }
    }

    String studentCode =
      "";

    if (studentCodePos >= 0) {
      int st =
        studentCodePos +
        strlen(
          "\"student_code\":\""
        );

      int en =
        claimed.indexOf(
          '"',
          st
        );

      if (en > st) {
        studentCode =
          claimed.substring(
            st,
            en
          );
      }
    }

    if (
      commandId > 0 &&
      (
        fingerprintId > 0 ||
        studentCode ==
          "__WIPE_ALL__"
      )
    ) {
      runFingerprintDelete(
        commandId,
        fingerprintId,
        studentCode
      );
    }

    return;
  }

  if (
    !attendanceMode &&
    !fingerprintEnrollmentInProgress &&
    response.indexOf(
      "\"has_enrollment_command\":true"
    ) >= 0
  ) {
    Serial.println(
      "[Enrollment] COMMAND DETECTED IN KIOSK CONFIG"
    );

    screen(
      "FINGERPRINT",
      "Enrollment queued",
      "Starting sensor..."
    );

    String claimed;

    if (
      !claimEnrollment(
        claimed
      )
    ) {
      Serial.println(
        "[Enrollment] Claim failed. Retrying on next config poll."
      );

      screen(
        "FINGERPRINT",
        "CLAIM FAILED",
        "Check Admin Mode"
      );

      return;
    }

    Serial.print(
      "[Enrollment] Claimed payload: "
    );

    Serial.println(
      claimed
    );

    Serial.println();

    Serial.println(
      "=============================="
    );

    Serial.println(
      " ENROLLMENT COMMAND CLAIMED"
    );

    Serial.println(
      "=============================="
    );

    int studentIdPos =
      claimed.indexOf(
        "\"student_id\":"
      );

    int fingerprintIdPos =
      claimed.indexOf(
        "\"fingerprint_id\":"
      );

    int studentCodePos =
      claimed.indexOf(
        "\"student_code\":\""
      );

    int studentId =
      0;

    int fingerprintId =
      0;

    if (studentIdPos >= 0) {
      int st =
        studentIdPos +
        strlen(
          "\"student_id\":"
        );

      int en =
        claimed.indexOf(
          ',',
          st
        );

      if (en < 0) {
        en =
          claimed.indexOf(
            '}',
            st
          );
      }

      if (en > st) {
        studentId =
          claimed.substring(
            st,
            en
          ).toInt();
      }
    }

    if (fingerprintIdPos >= 0) {
      int st =
        fingerprintIdPos +
        strlen(
          "\"fingerprint_id\":"
        );

      int en =
        claimed.indexOf(
          ',',
          st
        );

      if (en < 0) {
        en =
          claimed.indexOf(
            '}',
            st
          );
      }

      if (en > st) {
        fingerprintId =
          claimed.substring(
            st,
            en
          ).toInt();
      }
    }

    String studentCode =
      "";

    if (studentCodePos >= 0) {
      int st =
        studentCodePos +
        strlen(
          "\"student_code\":\""
        );

      int en =
        claimed.indexOf(
          '"',
          st
        );

      if (en > st) {
        studentCode =
          claimed.substring(
            st,
            en
          );
      }
    }

    Serial.printf(
      "Student ID: %d\n",
      studentId
    );

    Serial.printf(
      "Fingerprint ID: %d\n",
      fingerprintId
    );

    Serial.print(
      "Student Code: "
    );

    Serial.println(
      studentCode
    );

    if (
      studentId > 0 &&
      fingerprintId > 0 &&
      studentCode.length()
    ) {
      runFingerprintEnrollment(
        studentId,
        fingerprintId,
        studentCode
      );
    }

    else {
      Serial.println(
        "[Enrollment] INVALID CLAIM DATA"
      );

      red();

      beep(500);

      screen(
        "ENROLL ERROR",
        "Invalid command",
        "Check backend"
      );

      delay(1200);

      adminLeds();

      screen(
        "STANDBY",
        "Admin only",
        "Admin accessed"
      );
    }

    return;
  }

  if (
    response.indexOf(
      "\"has_wifi_command\":true"
    ) < 0
  ) {
    return;
  }

  int a =
    response.indexOf(
      "\"ssid\":\""
    );

  int b =
    response.indexOf(
      "\"",
      a + 8
    );

  int c =
    response.indexOf(
      "\"password\":\"",
      b
    );

  int d =
    response.indexOf(
      "\"",
      c + 12
    );

  if (
    a < 0 ||
    b < 0 ||
    c < 0 ||
    d < 0
  ) {
    return;
  }

  String ssid =
    response.substring(
      a + 8,
      b
    );

  String pass =
    response.substring(
      c + 12,
      d
    );

  saveWifi(
    ssid,
    pass
  );

  String ack;

  post(
    "/api/kiosk/config/ack",
    String(
      "{\"device_id\":\""
    ) +
    DEVICE_ID +
    "\"}",
    ack
  );

  screen(
    "WIFI",
    "RESTARTING"
  );

  delay(800);

  ESP.restart();
}

void scanFingerprint() {
  uint8_t result =
    finger.getImage();

  if (
    result ==
    FINGERPRINT_NOFINGER
  ) {
    return;
  }

  if (
    result !=
    FINGERPRINT_OK
  ) {
    return;
  }

  screen(
    "SCANNING",
    "Finger..."
  );

  if (
    finger.image2Tz() !=
    FINGERPRINT_OK
  ) {
    red();

    screen(
      "FAILED",
      "Try again"
    );

    beep(400);

    delay(1200);

    blue();

    return;
  }

  if (
    finger.fingerFastSearch() !=
    FINGERPRINT_OK
  ) {
    red();

    screen(
      "FAILED",
      "Not found"
    );

    beep(500);

    delay(1400);

    blue();

    return;
  }

  String body =
    String(
      "{\"device_id\":\""
    ) +
    DEVICE_ID +
    "\",\"fingerprint_id\":" +
    String(
      finger.fingerID
    ) +
    "}";

  String response;

  if (
    !post(
      "/api/kiosk/verify/fingerprint",
      body,
      response
    )
  ) {
    red();

    screen(
      "SERVER",
      "ERROR"
    );

    beep(500);

    delay(1200);

    blue();

    return;
  }

  if (
    response.indexOf(
      "\"pending\":true"
    ) >= 0
  ) {
    blue();

    if (
      response.indexOf(
        "\"waiting_for\":\"face\""
      ) >= 0
    ) {
      screen(
        "FINGER OK",
        "LOOK AT CAMERA",
        "Waiting for face"
      );
    }

    else {
      screen(
        "FINGER OK",
        "NEXT STEP",
        "Waiting for verification"
      );
    }

    beep(100);

    delay(700);
  }

  else if (
    response.indexOf(
      "\"verified\":true"
    ) >= 0 ||
    response.indexOf(
      "\"recognized\":true"
    ) >= 0
  ) {
    green();

    screen(
      "VERIFIED",
      "Attendance",
      "Recorded"
    );

    beep(100);

    delay(100);

    beep(100);

    delay(1200);
  }

  else {
    red();

    screen(
      "FAILED",
      "Not registered"
    );

    beep(500);

    delay(1500);
  }

  blue();
}

void setup() {
  Serial.begin(
    115200
  );

  delay(500);

  pinMode(
    RED_LED,
    OUTPUT
  );

  pinMode(
    GREEN_LED,
    OUTPUT
  );

  pinMode(
    BLUE_LED,
    OUTPUT
  );

  pinMode(
    BUZZER,
    OUTPUT
  );

  ledsOff();

  Wire.begin(
    OLED_SDA,
    OLED_SCL
  );

  if (
    !display.begin(
      SSD1306_SWITCHCAPVCC,
      0x3C
    )
  ) {
    Serial.println(
      "OLED initialization failed."
    );
  }

  FingerSerial.begin(
    57600,
    SERIAL_8N1,
    FINGER_RX,
    FINGER_TX
  );

  finger.begin(
    57600
  );

  screen(
    "STARTING"
  );

  if (
    !finger.verifyPassword()
  ) {
    red();

    screen(
      "AS608",
      "ERROR",
      "Check RX/TX + power"
    );

    while (true) {
      delay(1000);
    }
  }

  if (
    finger.getParameters() ==
    FINGERPRINT_OK
  ) {
    Serial.printf(
      "[AS608] capacity=%u security=%u packet=%u baud=%u\n",
      finger.capacity,
      finger.security_level,
      finger.packet_len,
      finger.baud_rate
    );
  }

  else {
    Serial.println(
      "[AS608] getParameters failed"
    );
  }

  if (!hasSavedWifi()) {
    screen(
      "NO WIFI",
      "Reset WiFi in",
      "5 seconds"
    );

    delay(1000);

    startSetupPortal();

    while (true) {
      setupServer.handleClient();
      delay(2);
    }
  }

  if (!connectSaved()) {
    Serial.println(
      "[WiFi] Saved network unavailable."
    );

    for (
      int remaining = 5;
      remaining >= 1;
      --remaining
    ) {
      screen(
        "NO WIFI",
        "Reset WiFi in",
        (
          String(remaining) +
          " seconds"
        ).c_str()
      );

      delay(1000);
    }

    startSetupPortal();

    while (true) {
      setupServer.handleClient();
      delay(2);
    }
  }

  setupMode = false;

  initCamera();

  registerNormalCameraRoutes();

  attendanceMode =
    true;

  blue();

  screen(
    "PAIRING",
    "Backend...",
    "Waiting for link"
  );

  discover();

  heartbeat();

  lastConfig =
    0;

  screen(
    "PAIRING",
    "Backend linked",
    "Syncing mode..."
  );
}

void loop() {
  if (
    !setupMode &&
    cameraReady
  ) {
    setupServer.handleClient();
  }

  if (setupMode) {
    setupServer.handleClient();
    delay(2);
    return;
  }

  if (
    WiFi.status() !=
    WL_CONNECTED
  ) {
    admin =
      false;

    screen(
      "WIFI",
      "OFFLINE"
    );

    screen(
      "NO WIFI",
      "Reset WiFi in",
      "5 seconds"
    );

    for (
      int remaining = 5;
      remaining >= 1 &&
      WiFi.status() != WL_CONNECTED;
      --remaining
    ) {
      screen(
        "NO WIFI",
        "Reset WiFi in",
        (
          String(remaining) +
          " seconds"
        ).c_str()
      );

      delay(1000);
    }

    if (!connectSaved()) {
      startSetupPortal();

      while (true) {
        setupServer.handleClient();
        delay(2);
      }
    }

    blue();

    screen(
      "PAIRING",
      "Backend...",
      "Waiting for link"
    );

    discover();

    if (admin) {
      heartbeat();

      screen(
        "PAIRING",
        "Backend linked",
        "Syncing mode..."
      );

      lastConfig =
        0;
    }

    return;
  }

  if (
    !admin ||
    millis() - lastDiscovery >
      15000
  ) {
    lastDiscovery =
      millis();

    if (!discover()) {
      admin =
        false;
    }
  }

  if (
    admin &&
    millis() - lastHeartbeat >
      10000
  ) {
    lastHeartbeat =
      millis();

    heartbeat();
  }

  if (
    admin &&
    millis() - lastConfig >
      CONFIG_POLL_INTERVAL
  ) {
    lastConfig =
      millis();

    pollConfig();
  }

  if (
    admin &&
    attendanceMode &&
    !fingerprintEnrollmentInProgress &&
    !fingerprintTestInProgress
  ) {
    digitalWrite(
      BLUE_LED,
      HIGH
    );

    if (
      attendanceBiometricRule !=
        "face_only" &&
      fingerprintCaptureSource ==
        "KIOSK"
    ) {
      scanFingerprint();
    }

    else if (
      attendanceBiometricRule ==
      "face_only"
    ) {
      static unsigned long lastFaceStatus =
        0;

      if (
        millis() -
        lastFaceStatus >
        3000
      ) {
        lastFaceStatus =
          millis();

        if (
          faceCaptureSource ==
          "KIOSK"
        ) {
          screen(
            "READY",
            "Face kiosk",
            "Scanning face..."
          );
        }

        else {
          screen(
            "READY",
            "Face PC",
            "Scanning face..."
          );
        }
      }
    }

    else {
      screen(
        "READY",
        "PC fingerprint",
        "Kiosk fingerprint OFF"
      );
    }
  }

  else if (
    admin &&
    !attendanceMode &&
    !fingerprintEnrollmentInProgress &&
    !fingerprintTestInProgress
  ) {
    adminLeds();
  }

  delay(20);
}