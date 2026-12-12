import { useLayoutEffect, useRef, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { APP_NAME } from "../brand";
import { CONTACT_EMAIL, CONTACT_NAME, CONTACT_PHONE, CONTACT_PHONE_LINK } from "../contact";
import createImage from "../assets/support/tao-lo-hang.png";
import uploadImage from "../assets/support/tai-chung-tu.png";
import reviewImage from "../assets/support/doc-gia-tri.png";
import compareImage from "../assets/support/doi-chieu.png";
import declarationImage from "../assets/support/doi-chieu-to-khai.png";
import exportImage from "../assets/support/xuat-excel.png";
import portrait from "../assets/support/tran-duc-dung.jpg";

const steps = [
  {
    id: "tao-lo-hang", title: "Tạo lô hàng", image: createImage, width: 1198, height: 369,
    alt: "Biểu mẫu Tạo lô hàng với mã FCL-MAU-01, tên khách hàng và nút tạo ở góc phải.",
    instruction: <>Từ <strong>Danh sách lô hàng</strong>, chọn <strong>Tạo lô hàng</strong> và nhập mã để tìm lại hồ sơ. Bạn có thể điền thêm tên khách hàng. Bấm <strong>Tạo lô hàng</strong> ở cuối biểu mẫu để sang màn hình tải chứng từ.</>,
  },
  {
    id: "tai-chung-tu", title: "Tải lên và xử lý chứng từ", image: uploadImage, width: 1198, height: 664,
    alt: "Vùng kéo thả tệp, danh sách hóa đơn và phiếu đóng gói cùng nút Xử lý chứng từ.",
    instruction: <>Kéo các tệp thuộc cùng lô vào vùng tải lên hoặc nhấn vào đó để chọn tệp PDF, Excel hay ảnh. Kiểm tra tên tệp trong danh sách và chọn <strong>Xử lý chứng từ</strong>. Bạn có thể theo dõi tiến độ của từng tệp trên màn hình xử lý.</>,
  },
  {
    id: "gia-tri-trich-xuat", title: "Kiểm tra giá trị trích xuất", image: reviewImage, width: 1451, height: 621,
    alt: "Số hóa đơn INV-MAU-01 được chọn ở bảng giá trị và đánh dấu trên hóa đơn gốc.",
    instruction: <>Chọn tệp bên <strong>Chứng từ nguồn</strong>. Trong <strong>Giá trị trích xuất</strong>, gõ tên trường hoặc giá trị cần tìm, chẳng hạn số hóa đơn. Bấm vào dòng kết quả để mở đúng trang hoặc ô trên chứng từ. Khi có tọa độ nguồn, ứng dụng sẽ đánh dấu vị trí đó.</>,
  },
  {
    id: "kiem-tra-cheo", title: "Đối chiếu giữa các chứng từ", image: compareImage, width: 1408, height: 609,
    alt: "Bảng đối chiếu hóa đơn với phiếu đóng gói, hiển thị số lượng trên từng chứng từ và kết quả.",
    instruction: <>Trong <strong>Kiểm tra chéo → Đối chiếu trọng yếu</strong>, mở cặp chứng từ cần xem. Trong hình, hóa đơn ghi 480 PCS còn phiếu đóng gói ghi 478 PCS. Bấm vào từng giá trị để xem nguồn của chênh lệch 2 PCS. Sau khi cập nhật dữ liệu, chọn <strong>Kiểm tra lại</strong>. Mục <strong>Sẵn sàng khai báo</strong> liệt kê những chỉ tiêu còn thiếu hoặc cần xác minh.</>,
  },
  {
    id: "doi-chieu-to-khai", title: "Đối chiếu với tờ khai", image: declarationImage, width: 1209, height: 677,
    alt: "Khung đối chiếu tờ khai PDF mẫu. Số hóa đơn khớp, tổng số kiện sai lệch giữa hai nguồn.",
    instruction: <>Nếu đã có tờ khai, chọn <strong>Kiểm tra &amp; xuất file</strong> trong lô hàng. Trên trang <strong>Đối chiếu</strong>, bấm <strong>Đối chiếu với tờ khai</strong> cạnh nút <strong>Tải file Excel</strong>. Kéo thả hoặc chọn một tệp PDF hay Excel của lô rồi bấm <strong>Bắt đầu đối chiếu</strong>.</>,
    detail: <>Xem các mục <strong>Sai lệch</strong> và <strong>Cần xác minh</strong> trước. Bảng hiển thị giá trị của hai bên và số trang hoặc ô Excel trên tờ khai. Mở <strong>Xem lý do bỏ qua</strong> nếu cần tìm các mục chưa đủ căn cứ so sánh. Nếu chọn nhầm tệp, bấm <strong>Xóa tệp</strong> và chọn lại.</>,
  },
  {
    id: "xuat-excel", title: "Tải file Excel", image: exportImage, width: 1209, height: 252,
    alt: "Trang Đối chiếu của lô mẫu có nút Tải file Excel và nút Sửa dữ liệu.",
    instruction: <>Từ lô hàng, chọn <strong>Kiểm tra &amp; xuất file</strong> để mở trang <strong>Đối chiếu</strong>. Nếu cần cập nhật kết quả trích xuất, chọn <strong>Sửa dữ liệu</strong> rồi quay lại trang này. Khi đã rà soát xong, bấm <strong>Tải file Excel</strong>. Bạn có thể tải Excel ngay cả khi chưa có tờ khai để đối chiếu.</>,
  },
];

function SupportLayout({ title, children, otherPage }: {
  title: string;
  children: ReactNode;
  otherPage: { to: string; label: string };
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const location = useLocation();
  useLayoutEffect(() => {
    const previousTitle = document.title;
    document.title = `${title} · ${APP_NAME}`;
    if (location.hash) {
      document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } else {
      // The support links can be opened from the bottom of a long shipment page.
      window.scrollTo(0, 0);
      heading.current?.focus({ preventScroll: true });
    }
    return () => { document.title = previousTitle; };
  }, [location.key, location.hash, title]);

  return (
    <div className="bg-canvas px-4 py-8 sm:px-8 sm:py-12">
      <div className="mx-auto max-w-[1080px]">
        <nav aria-label="Điều hướng hỗ trợ" className="type-caption mb-6 flex flex-wrap items-center justify-between gap-4">
          <Link to="/" className="text-action hover:underline">← Danh sách lô hàng</Link>
          <Link to={otherPage.to} className="text-action hover:underline">{otherPage.label}</Link>
        </nav>
        <h1 ref={heading} tabIndex={-1} className="type-display-md mb-6 text-ink focus:outline-none">{title}</h1>
        {children}
      </div>
    </div>
  );
}

export function UserGuidePage() {
  return (
    <SupportLayout title="Hướng dẫn sử dụng" otherPage={{ to: "/lien-he", label: "Liên hệ" }}>
      <p className="type-body mb-8 max-w-[68ch] text-ink-80">Theo dõi lô minh họa FCL-MAU-01 từ lúc tạo hồ sơ đến khi tải bảng Excel. Chọn một bước để đến phần bạn cần.</p>
      <div className="grid items-start gap-8 lg:grid-cols-[215px_minmax(0,1fr)] lg:gap-12">
        <nav aria-label="Các bước sử dụng" className="rounded-lg bg-parchment p-5 lg:sticky lg:top-6">
          <h2 className="type-body-strong mb-3 text-ink">Các bước thực hiện</h2>
          <ol className="type-caption list-decimal space-y-2 ps-5 text-ink-80">
            {steps.map((step) => (
              <li key={step.id}><a href={`#${step.id}`} className="text-action hover:underline">{step.title}</a></li>
            ))}
          </ol>
        </nav>
        <div className="min-w-0 space-y-10">
          {steps.map((step, index) => (
            <section key={step.id} id={step.id} aria-labelledby={`${step.id}-title`} className="scroll-mt-6">
              <h2 id={`${step.id}-title`} className="type-tagline text-ink">{index + 1}. {step.title}</h2>
              <p className="type-body mt-3 text-ink-80">{step.instruction}</p>
              {step.detail ? <p className="type-body mt-3 text-ink-80">{step.detail}</p> : null}
              <figure className="mt-4">
                <img src={step.image} alt={step.alt} width={step.width} height={step.height}
                  loading={index === 0 ? "eager" : "lazy"} className="block h-auto w-full rounded-md border border-hairline" />
                <figcaption className="type-caption mt-2 text-right">
                  <a href={step.image} target="_blank" rel="noreferrer" aria-label={`Xem ảnh lớn của bước ${index + 1} (mở thẻ mới)`} className="text-action hover:underline">Xem ảnh lớn</a>
                </figcaption>
              </figure>
            </section>
          ))}
        </div>
      </div>
    </SupportLayout>
  );
}

export function ContactPage() {
  return (
    <SupportLayout title="Liên hệ" otherPage={{ to: "/huong-dan", label: "Hướng dẫn sử dụng" }}>
      <div className="grid max-w-[850px] overflow-hidden rounded-lg border border-hairline sm:grid-cols-[minmax(0,300px)_minmax(0,1fr)]">
        <img src={portrait} width={1086} height={1448} alt={`${CONTACT_NAME} tại lễ tốt nghiệp`} className="block h-auto w-full" />
        <div className="flex flex-col justify-center gap-6 p-6 sm:p-8">
          <div>
            <h2 className="type-lead font-semibold text-ink">{CONTACT_NAME}</h2>
            <p className="type-body mt-3 text-ink-80">Khi cần hỗ trợ, bạn có thể gửi mã lô hàng và mô tả bước đang gặp khó khăn.</p>
          </div>
          <address className="border-t border-divider pt-5 not-italic">
            <dl className="space-y-4">
              <div>
                <dt className="type-caption-strong text-ink">Email</dt>
                <dd className="mt-1"><a href={`mailto:${CONTACT_EMAIL}`} className="type-body break-all text-action underline">{CONTACT_EMAIL}</a></dd>
              </div>
              <div>
                <dt className="type-caption-strong text-ink">Điện thoại</dt>
                <dd className="mt-1"><a href={CONTACT_PHONE_LINK} className="type-body text-action underline">{CONTACT_PHONE}</a></dd>
              </div>
            </dl>
          </address>
        </div>
      </div>
    </SupportLayout>
  );
}


export function PolicyPage({ kind }: { kind: "faq" | "privacy" | "terms" }) {
  const contents = {
    faq: { title: "Câu hỏi thường gặp", items: [
      ["Làm thế nào để xử lý chứng từ?", "Tạo lô hàng, tải các tệp thuộc cùng lô và chọn Xử lý chứng từ. Xem kết quả và đối chiếu trước khi xuất Excel."],
      ["Vì sao trích xuất mất thời gian?", "Tệp nhiều trang hoặc trang scan cần thêm thời gian nhận dạng và xử lý. Màn hình tiến độ cập nhật theo từng tệp."],
      ["Tôi sửa thông tin như thế nào?", "Mở lô hàng, chọn trường trong Giá trị trích xuất, xem chứng từ nguồn và chỉnh sửa hoặc xác nhận giá trị."],
      ["Tôi xóa lô hàng ở đâu?", "Trên danh sách lô hàng, chọn Xóa và xác nhận mã lô. Chứng từ vẫn được lưu trong hệ thống."]
    ] },
    privacy: { title: "Quyền riêng tư", items: [
      ["Dữ liệu được xử lý", "Ứng dụng xử lý chứng từ và thông tin bạn tải lên để trích xuất, đối chiếu và xuất báo cáo. Tệp và kết quả được lưu trong hệ thống vận hành ứng dụng."],
      ["Dịch vụ AI", "Ứng dụng có thể gửi nội dung hoặc hình ảnh trang chứng từ tới cổng AI được cấu hình để trích xuất. Người quản trị cần kiểm tra nhà cung cấp và cấu hình trước khi xử lý dữ liệu nhạy cảm."],
      ["Bảo vệ dữ liệu", "Chỉ người được phép nên truy cập hệ thống, máy chủ, bản sao lưu và khóa API. Người quản trị chịu trách nhiệm thiết lập quyền truy cập và bảo vệ các thành phần này."],
      ["Xóa lô hàng", "Nút Xóa đưa lô khỏi danh sách. Chứng từ và dữ liệu vẫn được lưu trong hệ thống. Liên hệ người quản trị nếu cần xử lý dữ liệu đã lưu."]
    ] },
    terms: { title: "Điều khoản sử dụng", items: [
      ["Phạm vi", "Ứng dụng hỗ trợ đọc, trích xuất, đối chiếu chứng từ và tạo báo cáo theo cấu hình của đơn vị vận hành."],
      ["Kiểm tra kết quả", "Người sử dụng cần kiểm tra chứng từ gốc và xác nhận thông tin trước khi sử dụng kết quả để khai báo hoặc ra quyết định."],
      ["Sử dụng dữ liệu", "Chỉ tải lên chứng từ mà bạn được phép xử lý. Người sử dụng và người quản trị cần thực hiện các quy định của tổ chức về bảo mật và truy cập dữ liệu."],
      ["Hỗ trợ", "Liên hệ người quản trị hoặc sử dụng trang Liên hệ khi cần hỗ trợ về ứng dụng."]
    ] }
  };
  const page = contents[kind];
  return <SupportLayout title={page.title} otherPage={{to: "/huong-dan", label: "Hướng dẫn sử dụng"}}>
    <div className="space-y-7 max-w-[75ch]">{page.items.map(([title, body]) =>
      <section key={title}><h2 className="type-body-strong text-ink">{title}</h2><p className="type-body mt-2 text-ink-80">{body}</p></section>
    )}</div>
  </SupportLayout>;
}
