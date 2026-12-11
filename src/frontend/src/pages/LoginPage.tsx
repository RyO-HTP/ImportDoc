import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import { CONTACT_EMAIL } from "../contact";
import dawn from "../assets/logistics/port-dawn.jpg";
import night from "../assets/logistics/road-night.jpg";

const accessEmail = `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent("Xin cấp quyền sử dụng ImportDoc AI")}`;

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
  const login = useMutation({ mutationFn: api.login, onSuccess: onAuthenticated });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (status === "ready" && code.trim() && !login.isPending) login.mutate(code.trim());
  }

  return (
    <main className="importdoc-access">
      <section className="importdoc-access-visual" aria-label="ImportDoc AI">
        <picture className="importdoc-access-photo importdoc-access-photo-night" aria-hidden="true">
          <source media="(prefers-reduced-motion: reduce)" srcSet={dawn} />
          <img src={night} alt="" />
        </picture>
        <img className="importdoc-access-photo importdoc-access-photo-dawn" src={dawn} alt="" fetchPriority="high" />
        <div className="importdoc-access-sweep" aria-hidden="true" />
        <div className="importdoc-access-brand">
          <img src="/importdoc-mark.png" alt="" width="42" height="42" />
          <span>ImportDoc AI</span>
        </div>
        <div className="importdoc-access-intro">
          <p className="importdoc-access-headline">
            <span>Chứng từ nhập khẩu,</span>
            <span>quản lý theo từng lô.</span>
          </p>
          <p>Trích xuất dữ liệu, đối chiếu chứng từ và xuất Excel trong cùng một nơi.</p>
        </div>
      </section>

      <section className="importdoc-access-panel" aria-labelledby="importdoc-login-title">
        <div className="importdoc-access-inner">
          <h1 id="importdoc-login-title">Đăng nhập</h1>
          <p>Nhập mã truy cập do quản trị viên cấp.</p>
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
                {status === "loading" ? "Đang kết nối…" : login.isPending ? "Đang đăng nhập…" : "Vào ImportDoc"}
              </button>
            )}
          </form>

          <div className="importdoc-access-contact">
            <p>Chưa có mã truy cập?</p>
            <a href={accessEmail}>Liên hệ xin quyền <span aria-hidden="true">↗</span></a>
          </div>
        </div>
      </section>
    </main>
  );
}
