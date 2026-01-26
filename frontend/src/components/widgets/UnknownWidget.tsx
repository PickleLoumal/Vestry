import { AlertTriangle } from 'lucide-react';
import { Card, CardContent } from '../ui/Card'

export const UnknownWidget: React.FC<{ widget: any }> = ({ widget }) => (
  <Card className="bg-amber-50 border-amber-200">
    <CardContent className="flex items-center gap-3 py-4">
      <AlertTriangle className="text-amber-500 w-5 h-5" />
      <div>
        <p className="font-mono text-xs font-medium text-brown-900">Unsupported Widget</p>
        <p className="text-[10px] font-mono text-brown-900/50">
          Type: {widget?.widget || 'unknown'}
        </p>
      </div>
    </CardContent>
  </Card>
)

