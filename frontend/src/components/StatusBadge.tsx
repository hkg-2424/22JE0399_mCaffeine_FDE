import { CheckCircle2, Clock, FileEdit, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { POStatus } from "@/types/po";

export function StatusBadge({ status }: { status: POStatus }) {
  switch (status) {
    case "APPROVED":
      return (
        <Badge variant="approved">
          <CheckCircle2 className="h-3 w-3" />
          APPROVED
        </Badge>
      );
    case "SUBMITTED":
      return (
        <Badge variant="submitted">
          <Clock className="h-3 w-3" />
          SUBMITTED
        </Badge>
      );
    case "REJECTED":
      return (
        <Badge variant="rejected">
          <XCircle className="h-3 w-3" />
          REJECTED
        </Badge>
      );
    default:
      return (
        <Badge variant="draft">
          <FileEdit className="h-3 w-3" />
          DRAFT
        </Badge>
      );
  }
}
