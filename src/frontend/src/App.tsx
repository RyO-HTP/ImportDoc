import { Navigate, Route, Routes } from "react-router-dom";
import Shell from "./components/Shell";
import ShipmentsPage from "./pages/ShipmentsPage";
import UploadPage from "./pages/UploadPage";
import ProcessingPage from "./pages/ProcessingPage";
import ReviewPage from "./pages/ReviewPage";
import VerifyPage from "./pages/VerifyPage";
import ExportPage from "./pages/ExportPage";
import { ContactPage, UserGuidePage, PolicyPage } from "./pages/SupportPages";

export default function App() {
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<ShipmentsPage />} />
        <Route path="/logistics-travel-booking.html" element={<Navigate to="/" replace />} />
        <Route path="/huong-dan" element={<UserGuidePage />} />
        <Route path="/cau-hoi" element={<PolicyPage kind="faq" />} />
        <Route path="/quyen-rieng-tu" element={<PolicyPage kind="privacy" />} />
        <Route path="/dieu-khoan" element={<PolicyPage kind="terms" />} />
        <Route path="/lien-he" element={<ContactPage />} />
        <Route path="/shipments/:id/upload" element={<UploadPage />} />
        <Route path="/shipments/:id/processing" element={<ProcessingPage />} />
        <Route path="/shipments/:id/review" element={<ReviewPage />} />
        <Route path="/shipments/:id/verify" element={<VerifyPage />} />
        <Route path="/shipments/:id/export" element={<ExportPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  );
}
