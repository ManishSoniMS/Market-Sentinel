import { Banner } from "../ui/Banner";
import { READER_REASON } from "./context";

export function ReaderBanner() {
  return <Banner kind="warn">{READER_REASON}</Banner>;
}
