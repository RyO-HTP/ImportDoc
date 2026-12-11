import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import { CONTACT_EMAIL, CONTACT_NAME, CONTACT_PHONE, CONTACT_PHONE_LINK } from "../contact";
// Port footage by willy one, used under the Pexels License.
import portPoster from "../assets/logistics/access-port.jpg";
import portVideo from "../assets/logistics/access-port.mp4";
import portrait from "../assets/support/tran-duc-dung.jpg";

const accessEmail = `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent("Xin cấp quyền sử dụng ImportDoc AI")}`;

function PortScene() {
  const video = useRef<HTMLVideoElement>(null);
  const [allowMotion, setAllowMotion] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [hasFrame, setHasFrame] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    function updateMotion() {
      setAllowMotion(!preference.matches);
      if (preference.matches) {
        setHasFrame(false);
        setPlaying(false);
      }
    }
    updateMotion();
    preference.addEventListener("change", updateMotion);
    return () => preference.removeEventListener("change", updateMotion);
  }, []);

  function togglePlayback() {
    const player = video.current;
    if (!player) return;
    if (player.paused) {
      void player.play().catch(() => setPlaying(false));
    } else {
      player.pause();
    }
  }

  return (
    <section className="importdoc-access-visual" aria-label="ImportDoc AI">
      <img className="importdoc-access-media" src={portPoster} alt="" fetchPriority="high" />
      {allowMotion && !failed && (
        <video
          ref={video}
          className="importdoc-access-media importdoc-access-video"
          data-show={hasFrame}
          aria-hidden="true"
          autoPlay
          muted
          playsInline
          loop
          preload="none"
          src={portVideo}
          onPlaying={() => { setHasFrame(true); setPlaying(true); }}
          onPause={() => setPlaying(false)}
          onError={() => setFailed(true)}
        />
      )}
      <div className="importdoc-access-sweep" aria-hidden="true" />
      <div className="importdoc-access-brand">
        <img src="/importdoc-mark.png" alt="" width="42" height="42" />
        <span>ImportDoc AI</span>
      </div>
      <div className="importdoc-access-visual-footer">
        <div className="importdoc-access-intro">
          <p className="importdoc-access-headline">
            <span>Chứng từ nhập khẩu,</span>
            <span>quản lý theo từng lô.</span>
          </p>
          <p>Trích xuất dữ liệu, đối chiếu chứng từ và xuất Excel trong cùng một nơi.</p>
        </div>
        {allowMotion && !failed && (
          <button
            type="button"
            className="importdoc-access-playback"
            aria-label={playing ? "Tạm dừng video nền" : "Phát video nền"}
            title={playing ? "Tạm dừng video nền" : "Phát video nền"}
            onClick={togglePlayback}
          >
            <span className={playing ? "importdoc-icon-pause" : "importdoc-icon-play"} aria-hidden="true" />
          </button>
        )}
      </div>
    </section>
  );
}

export default function LoginPage({
  status,
  onRetry,
  onAuthenticated,
}: {
  status: "loading" | "ready" | "unavailable" | "unconfigured";
  onRetry: () => void;
  onAuthenticated: () => void;
}) {
  const [code, setCode] = useState("");
  const [visible, setVisible] = useState(false);
  const contactDialog = useRef<HTMLDialogElement>(null);
  const login = useMutation({ mutationFn: api.login, onSuccess: onAuthenticated });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (status === "ready" && code.trim() && !login.isPending) login.mutate(code.trim());
  }

  return (
    <main className="importdoc-access">
      <PortScene />
      <section className="importdoc-access-panel" aria-labelledby="importdoc-login-title">
        <div className="importdoc-access-inner">
          <header className="importdoc-access-heading">
            <h1 id="importdoc-login-title">Đăng nhập</h1>
            <p>Nhập mã truy cập do quản trị viên cấp.</p>
          </header>
          <form className="importdoc-access-form" onSubmit={submit}>
            <label htmlFor="importdoc-access-code">Mã truy cập</label>
            <div className="importdoc-access-input">
              <input
                id="importdoc-access-code"
                name="access-code"
                type={visible ? "text" : "password"}
                autoComplete="current-password"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={256}
                placeholder="Nhập mã của bạn"
                value={code}
                onChange={(event) => {
                  setCode(event.target.value);
                  if (login.isError) login.reset();
                }}
                aria-invalid={login.isError || undefined}
                aria-describedby={login.isError ? "importdoc-login-error" : undefined}
              />
              <button type="button" onClick={() => setVisible((value) => !value)}>
                {visible ? "Ẩn mã" : "Hiện mã"}
              </button>
            </div>
            {login.isError && <p id="importdoc-login-error" className="importdoc-access-error" role="alert">{login.error.message}</p>}
            {status === "unconfigured" && <p className="importdoc-access-error" role="status">Quản trị viên cần cấu hình mã truy cập cho máy chủ này.</p>}
            {status === "unavailable" ? (
              <button className="importdoc-access-submit" type="button" onClick={onRetry}>
                Thử kết nối lại
              </button>
            ) : (
              <button className="importdoc-access-submit" type="submit" disabled={status !== "ready" || !code.trim() || login.isPending}>
                {(status === "loading" || login.isPending) && <span className="importdoc-access-spinner" aria-hidden="true" />}
                {status === "loading" ? "Đang kết nối…" : login.isPending ? "Đang đăng nhập…" : "Vào ImportDoc"}
                {status === "ready" && !login.isPending && <span className="importdoc-access-arrow" aria-hidden="true">→</span>}
              </button>
            )}
          </form>

          <div className="importdoc-access-contact">
            <p>Chưa có mã truy cập?</p>
            <button
              type="button"
              aria-haspopup="dialog"
              aria-controls="importdoc-access-contact-dialog"
              onClick={() => contactDialog.current?.showModal()}
            >
              Liên hệ xin quyền <span aria-hidden="true">↗</span>
            </button>
          </div>
        </div>
      </section>
      <dialog
        ref={contactDialog}
        id="importdoc-access-contact-dialog"
        className="importdoc-access-dialog"
        aria-labelledby="importdoc-access-contact-title"
        onClick={(event) => {
          if (event.target === event.currentTarget) event.currentTarget.close();
        }}
      >
        <div className="importdoc-access-dialog-content">
          <button type="button" className="importdoc-access-dialog-close" aria-label="Đóng" onClick={() => contactDialog.current?.close()}>
            <span aria-hidden="true">×</span>
          </button>
          <h2 id="importdoc-access-contact-title">Liên hệ xin quyền</h2>
          <p>Liên hệ để nhận mã truy cập ImportDoc AI.</p>
          <div className="importdoc-access-person">
            <img src={portrait} alt="" width="72" height="72" loading="lazy" />
            <strong>{CONTACT_NAME}</strong>
          </div>
          <address className="importdoc-access-details">
            <a href={accessEmail}>
              <span>Email</span>
              <strong>{CONTACT_EMAIL}</strong>
              <span aria-hidden="true">↗</span>
            </a>
            <a href={CONTACT_PHONE_LINK}>
              <span>Điện thoại</span>
              <strong>{CONTACT_PHONE}</strong>
              <span aria-hidden="true">↗</span>
            </a>
          </address>
        </div>
      </dialog>
    </main>
  );
}
