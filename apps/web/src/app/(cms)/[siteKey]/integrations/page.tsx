'use client'

import { HubIntegrationPanel } from '@/components/HubIntegrationPanel'
import { Panel } from '@/components/ui'

export default function IntegrationsPage() {
  return (
    <div className="sites-stack">
      <Panel
        title="Интеграции"
        lead="Связи CMS с внешними сервисами WorldCash"
        headingId="integrations-heading"
      >
        <p className="muted">
          Редакторский канон статей — Content Hub. Здесь видно, настроена ли
          machine-синхронизация и когда она последний раз прошла успешно.
        </p>
      </Panel>
      <HubIntegrationPanel headingId="integrations-hub" />
    </div>
  )
}
