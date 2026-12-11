import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { Button, ButtonLink, Container } from "./ui";

const productLinks = [
  { to: "/", label: "Danh sách lô hàng" },
];
const precisionLinks = [
  { to: "/", label: "Lô hàng" },
  { to: "/huong-dan#tai-chung-tu", label: "Tài liệu" },
  { to: "/huong-dan#xuat-excel", label: "Xuất Excel" },
];
const supportLinks = [{ to: "/lien-he", label: "Hỗ trợ" }];
const routeSearchPage = "/logistics-travel-booking.html";

const navLinkClasses =
  "type-nav-link inline-flex min-h-11 items-center text-body-on-dark opacity-85 sm:min-h-0";

export function GlobalNav() {
  return (
    <nav aria-label="Điều hướng chính" className="bg-black text-body-on-dark">
      <Container width="content" className="px-4 sm:px-6">
        <div className="flex h-11 items-center justify-between gap-3 sm:gap-6">
          <Link to="/" className="flex shrink-0 items-center gap-2">
            <span aria-hidden="true" className="h-3.5 w-3.5 rounded-full border border-body-on-dark" />
            <span className="type-body-strong text-body-on-dark">ImportDoc AI</span>
          </Link>
          <ul className="hidden items-center gap-5 min-[834px]:flex">
            {productLinks.map((link) => (
              <li key={link.to}>
                <NavLink to={link.to} end className={navLinkClasses}>
                  {link.label}
                </NavLink>
              </li>
            ))}
            {precisionLinks.map((link) => (
              <li key={link.label}>
                <Link to={link.to} className={navLinkClasses}>
                  {link.label}
                </Link>
              </li>
            ))}
            <li><a href={routeSearchPage} className={navLinkClasses}>Tra cứu tuyến</a></li>
            {supportLinks.map((link) => (
              <li key={link.label}>
                <Link to={link.to} className={navLinkClasses}>
                  {link.label}
                </Link>
              </li>
            ))}
          </ul>
          <div className="flex shrink-0 items-center gap-2 min-[834px]:hidden">
            <a href={routeSearchPage} className={navLinkClasses}>Tra tuyến</a>
            <ButtonLink to="/" size="sm" className="min-h-9 px-3 text-fine-print">
              Lô hàng
            </ButtonLink>
          </div>
        </div>
      </Container>
    </nav>
  );
}

export function SubNav({
  title,
  links = [],
  cta,
}: {
  title: ReactNode;
  links?: { label: string; to?: string; href?: string; current?: boolean }[];
  cta?: ReactNode;
}) {
  return (
    <div className="sticky top-0 z-30 border-b border-black/[0.08] bg-parchment/80 backdrop-blur-xl backdrop-saturate-150">
      <Container width="content" className="px-4 sm:px-6">
        <div className="flex h-[52px] items-center justify-between gap-6">
          <p className="type-tagline truncate text-ink">{title}</p>
          <div className="flex shrink-0 items-center gap-5">
            <nav aria-label="Điều hướng trên trang" className="hidden items-center gap-5 sm:flex">
              {links.map((link) =>
                link.to ? (
                  <Link
                    key={link.label}
                    to={link.to}
                    aria-current={link.current ? "page" : undefined}
                    className={`type-caption ${link.current ? "text-action" : "text-ink-80"}`}
                  >
                    {link.label}
                  </Link>
                ) : (
                  <a
                    key={link.label}
                    href={link.href ?? "#"}
                    aria-current={link.current ? "page" : undefined}
                    className={`type-caption ${link.current ? "text-action" : "text-ink-80"}`}
                  >
                    {link.label}
                  </a>
                ),
              )}
            </nav>
            {cta ? <div className="shrink-0">{cta}</div> : null}
          </div>
        </div>
      </Container>
    </div>
  );
}

type FooterDefinition = {
  label: string;
  name?: string;
  definition: string;
  purpose: string;
};

const footerColumns: { heading: string; links: ({ label: string; to: string } | FooterDefinition)[] }[] = [
  {
    heading: "Vận hành",
    links: [
      { label: "Danh sách lô hàng", to: "/" },
      { label: "Tải lên chứng từ", to: "/huong-dan#tai-chung-tu" },
      { label: "Trích xuất dữ liệu", to: "/huong-dan#tai-chung-tu" },
      { label: "Xem lại trường", to: "/huong-dan#gia-tri-trich-xuat" },
      { label: "Xuất Excel", to: "/huong-dan#xuat-excel" },
    ],
  },
  {
    heading: "Chứng từ",
    links: [
      {
        label: "Commercial Invoice", name: "Hóa đơn thương mại",
        definition: "Hóa đơn do người bán phát hành, ghi hàng hóa, đơn giá, tổng trị giá và đồng tiền giao dịch.",
        purpose: "Đối chiếu giao dịch với bộ hồ sơ và làm căn cứ khai thông tin hóa đơn, xác định trị giá hải quan.",
      },
      {
        label: "Packing List", name: "Phiếu đóng gói",
        definition: "Bảng kê cách đóng gói lô hàng, thường ghi số kiện, quy cách đóng gói, khối lượng tịnh, khối lượng cả bì và thể tích.",
        purpose: "Kiểm đếm hàng và đối chiếu số kiện, khối lượng hoặc thể tích theo container hoặc theo toàn lô.",
      },
      {
        label: "Sales Contract", name: "Hợp đồng mua bán ngoại thương",
        definition: "Thỏa thuận giữa người bán và người mua về hàng hóa, số lượng, giá, thanh toán và điều kiện giao hàng.",
        purpose: "Đối chiếu hàng hóa và các điều khoản thương mại trên hóa đơn với nội dung hai bên đã thỏa thuận.",
      },
      {
        label: "Bill of Lading (B/L)", name: "Vận đơn đường biển",
        definition: "Chứng từ vận tải do người vận chuyển hoặc đại diện phát hành, xác nhận đã nhận hàng để chở hoặc đã xếp hàng lên tàu.",
        purpose: "Dùng số vận đơn và các thông tin như cảng xếp, cảng dỡ, số container và seal để đối chiếu hồ sơ vận tải.",
      },
      {
        label: "Certificate of Origin (C/O)", name: "Giấy chứng nhận xuất xứ hàng hóa",
        definition: "Chứng từ xác nhận xuất xứ của hàng hóa theo quy tắc xuất xứ áp dụng.",
        purpose: "Chứng minh xuất xứ khi làm thủ tục hải quan và làm căn cứ xem xét ưu đãi thuế quan nếu đáp ứng điều kiện.",
      },
      {
        label: "Arrival Notice (A/N)", name: "Giấy báo hàng đến",
        definition: "Thông báo của hãng tàu, đại lý hoặc đơn vị giao nhận về lô hàng đến, thường ghi số vận đơn, tàu, chuyến và thời gian đến dự kiến (ETA).",
        purpose: "Theo dõi lịch tàu và chuẩn bị thủ tục nhận container tại cảng đến.",
      },
      {
        label: "Tờ khai hải quan", name: "Customs Declaration",
        definition: "Bản khai do người khai nộp cho cơ quan hải quan, ghi loại hình, thông tin lô hàng và các chỉ tiêu như mã HS, xuất xứ và trị giá.",
        purpose: "Đăng ký thủ tục nhập khẩu và cung cấp dữ liệu để cơ quan hải quan kiểm tra, xác định nghĩa vụ thuế khi áp dụng.",
      },
    ],
  },
  {
    heading: "Đối soát",
    links: [
      {
        label: "Kiểm tra chứng từ",
        definition: "Rà soát loại chứng từ, tính đầy đủ, khả năng đọc và các trường cần thiết trên từng tài liệu.",
        purpose: "Xác định chứng từ hoặc thông tin cần bổ sung trước khi đối chiếu hồ sơ nhập khẩu.",
      },
      {
        label: "Đối chiếu chéo chứng từ",
        definition: "So sánh các trường có cùng ý nghĩa nghiệp vụ giữa những chứng từ thuộc cùng lô hàng.",
        purpose: "Phát hiện thông tin thiếu nhất quán, ví dụ tổng số kiện hoặc số container giữa phiếu đóng gói và vận đơn.",
      },
      {
        label: "Chuẩn hóa dữ liệu",
        definition: "Đưa ngày tháng, đơn vị tính và cách trình bày số về dạng thống nhất để so sánh, đồng thời giữ giá trị gốc để tra cứu.",
        purpose: "Nhận ra các cách ghi tương đương như KG và KGS, đồng thời giữ các ký tự và số 0 đầu trong mã định danh.",
      },
      {
        label: "Cảnh báo sai lệch",
        definition: "Thông báo khi các giá trị có thể đối chiếu khác nhau, hoặc khi chênh lệch cần được xác minh từ chứng từ gốc.",
        purpose: "Giúp nhân viên ưu tiên kiểm tra những mục có thể ảnh hưởng đến dữ liệu khai báo hoặc việc nhận hàng.",
      },
      {
        label: "Đối chiếu tờ khai",
        definition: "So sánh các chỉ tiêu có dữ liệu ở cả hai bên giữa tờ khai tải lên và dữ liệu đã rà soát của đúng lô hàng.",
        purpose: "Phát hiện số hóa đơn, trị giá, vận đơn hoặc các chỉ tiêu khác cần kiểm tra trước khi dùng tờ khai.",
      },
    ],
  },
  {
    heading: "Hỗ trợ",
    links: [
      { label: "Hướng dẫn sử dụng", to: "/huong-dan" },
      { label: "Câu hỏi thường gặp", to: "/cau-hoi" },
      { label: "Liên hệ", to: "/lien-he" },
      { label: "Quyền riêng tư", to: "/quyen-rieng-tu" },
      { label: "Điều khoản", to: "/dieu-khoan" },
    ],
  },
];

export function Footer() {
  const [definition, setDefinition] = useState<FooterDefinition | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  useEffect(() => {
    if (definition && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [definition]);

  return (
    <footer className="bg-parchment text-ink-80">
      <Container width="content" className="px-4 py-16 sm:px-6">
        <div className="grid grid-cols-2 gap-8 sm:grid-cols-4">
          {footerColumns.map((column) => (
            <div key={column.heading}>
              <h2 className="type-caption-strong mb-2 text-ink">{column.heading}</h2>
              <ul className="list-none p-0">
                {column.links.map((link) => (
                  <li key={link.label}>
                    {"to" in link ? (
                      <Link to={link.to} className="type-dense-link text-ink-80">
                        {link.label}
                      </Link>
                    ) : (
                      <button type="button" aria-haspopup="dialog" className="type-dense-link max-w-full cursor-pointer text-left text-ink-80"
                        onClick={(event) => {
                          trigger.current = event.currentTarget;
                          setDefinition(link);
                        }}>
                        {link.label}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="mt-12 border-t border-hairline pt-6">
          <p className="text-fine-print text-ink-48">
            © ImportDoc AI. Bản quyền được bảo lưu.
          </p>
          <p className="mt-1 text-fine-print text-ink-48">
            Số liệu trích xuất chỉ mang tính hỗ trợ — luôn kiểm tra chứng từ gốc trước khi khai báo.
          </p>
        </div>
      </Container>
      <dialog ref={dialog} aria-labelledby={titleId}
        className="fixed inset-0 m-auto max-h-[calc(100%-2rem)] w-[calc(100%-2rem)] max-w-[480px] overflow-y-auto rounded-lg border border-hairline bg-canvas p-0 text-ink shadow-xl backdrop:bg-black/30"
        onClick={(event) => {
          if (event.target === event.currentTarget) event.currentTarget.close();
        }}
        onClose={() => {
          setDefinition(null);
          trigger.current?.focus({ preventScroll: true });
        }}>
        {definition && (
          <div className="p-6">
            <h2 id={titleId} className="type-tagline text-ink">{definition.label}</h2>
            {definition.name && <p className="type-caption mt-1 text-ink-48">{definition.name}</p>}
            <p className="type-body mt-4 text-ink-80">{definition.definition}</p>
            <h3 className="type-caption-strong mt-4 text-ink">Mục đích sử dụng</h3>
            <p className="type-body mt-1 text-ink-80">{definition.purpose}</p>
            <div className="mt-5 flex justify-end">
              <Button type="button" variant="secondary" size="sm" onClick={() => dialog.current?.close()}>Đóng</Button>
            </div>
          </div>
        )}
      </dialog>
    </footer>
  );
}

export function Main({
  children,
  footer = true,
  nav = true,
}: {
  children: ReactNode;
  footer?: boolean;
  nav?: boolean;
}) {
  return (
    <div className="flex min-h-screen flex-col bg-parchment text-ink">
      {nav ? <GlobalNav /> : null}
      <div className="flex-1">{children}</div>
      {footer ? <Footer /> : null}
    </div>
  );
}

export interface ShellProps {
  children: ReactNode;
  subNav?: ReactNode;
  footer?: boolean;
}

export default function Shell({ children, subNav, footer = true }: ShellProps) {
  return (
    <div className="flex min-h-screen flex-col bg-parchment text-ink">
      <a
        href="#noi-dung"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-sm focus:bg-canvas focus:px-3 focus:py-2 focus:text-caption focus:text-action"
      >
        Bỏ qua điều hướng
      </a>
      <GlobalNav />
      {subNav}
      <main id="noi-dung" className="flex-1">
        {children}
      </main>
      {footer ? <Footer /> : null}
    </div>
  );
}
