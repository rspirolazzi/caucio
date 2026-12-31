export interface paths {
    "/admin/plans": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar los planes activos y su límite */
        get: operations["listPlans"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar comercios */
        get: operations["listTenants"];
        put?: never;
        /** Iniciar el alta de un tenant */
        post: operations["createTenant"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar un tenant y el estado de su provisioning */
        get: operations["getTenant"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Cambiar el nombre visible */
        patch: operations["renameTenant"];
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/health-checks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Comprobar la salud ahora */
        post: operations["checkTenantHealth"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/provisioning-attempts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar los intentos de provisioning del tenant */
        get: operations["listAttempts"];
        put?: never;
        /** Crear un intento nuevo para un tenant con provisioning fallido */
        post: operations["retryProvisioning"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar el detalle de un intento */
        get: operations["getAttempt"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reintentar la limpieza de un intento fallido */
        post: operations["retryProvisioningCleanup"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/users": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar los usuarios del comercio */
        get: operations["listTenantUsers"];
        put?: never;
        /** Crear un usuario del comercio */
        post: operations["createTenantUser"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/users/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Revocar un usuario */
        delete: operations["revokeTenantUser"];
        options?: never;
        head?: never;
        /** Cambiar el rol */
        patch: operations["changeTenantUserRole"];
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/users/{user_id}/temporary-password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Generar una contraseña temporal nueva */
        post: operations["resetTenantUserPassword"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}/source-config": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar la configuración de ingesta de un canal */
        get: operations["getChannelSourceConfig"];
        /** Configurar o rotar el secreto HMAC de un canal */
        put: operations["configureChannelSource"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}/source-config/disable": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Deshabilitar la ingesta de un canal */
        post: operations["disableChannelSource"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}/source-config/enable": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Habilitar la ingesta de un canal */
        post: operations["enableChannelSource"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/webhook-metrics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar métricas de ingesta por canal */
        get: operations["getWebhookMetrics"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/webhook-deliveries": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar entregas de webhook del tenant */
        get: operations["listWebhookDeliveries"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/ingestion-alerts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar alertas de mapeo faltante del tenant */
        get: operations["listIngestionAlerts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/order-states": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar el catálogo de estados del pedido de un tenant */
        get: operations["getOrderStateCatalog"];
        put?: never;
        /** Crear una nueva versión del catálogo de estados */
        post: operations["createOrderStateCatalogVersion"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/order-states/versions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar las versiones del catálogo de estados */
        get: operations["listOrderStateCatalogVersions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/license": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar plan, uso del límite, licencia y operación en curso */
        get: operations["getLicense"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/suspend": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Suspender un tenant */
        post: operations["suspendTenant"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/reactivate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reactivar un tenant suspendido */
        post: operations["reactivateTenant"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/plan": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Cambiar el plan de un tenant */
        put: operations["changeTenantPlan"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/license-operations/{operation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar los pasos de una operación */
        get: operations["getLicenseOperation"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/license-operations/{operation_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reintentar los pasos pendientes de una operación incompleta */
        post: operations["retryLicenseOperation"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/license-audit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar el historial de licencia, del más nuevo al más viejo */
        get: operations["listLicenseAudit"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Agregar un canal */
        post: operations["addChannel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Quitar un canal */
        delete: operations["removeChannel"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}/removal-impact": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar qué se perdería al quitar un canal */
        get: operations["getChannelRemovalImpact"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channel-changes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar los cambios de canales, del más nuevo al más viejo */
        get: operations["listChannelChanges"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channel-changes/{change_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reintentar un cambio incompleto */
        post: operations["retryChannelChange"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}/connection": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar la conexión real de un canal, sin claves */
        get: operations["getChannelConnection"];
        /** Conectar un canal, o reemplazar su conexión */
        put: operations["connectChannel"];
        post?: never;
        /** Desconectar un canal y volver al formato de prueba */
        delete: operations["disconnectChannel"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/tenants/{tenant_id}/channels/{channel}/connection/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Volver a comprobar la conexión de un canal */
        post: operations["checkChannelConnection"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/operators": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar operadores */
        get: operations["listOperators"];
        put?: never;
        /** Crear un operador */
        post: operations["createOperator"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/operators/{operator_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Cambiar el rol o el estado */
        patch: operations["updateOperator"];
        trace?: never;
    };
    "/admin/operators/{operator_id}/reset-access": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Restablecer contraseña y segundo factor */
        post: operations["resetOperatorAccess"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/admin/activity": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consultar la actividad, de la más nueva a la más vieja */
        get: operations["listActivity"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Login Endpoint */
        post: operations["login"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Session Endpoint */
        get: operations["getSession"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/logout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Logout Endpoint */
        post: operations["logout"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/setup/password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Setup Password Endpoint */
        post: operations["setupPassword"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/setup/mfa": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Setup Mfa Endpoint */
        post: operations["setupMfa"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/setup/mfa/confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirm Mfa Endpoint */
        post: operations["confirmMfa"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/internal/notifications/deliveries": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Send Delivery */
        post: operations["sendDelivery"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/internal/notifications/deliveries/{delivery_id}/attempts/{attempt}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Delivery Result */
        get: operations["getDeliveryResult"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/internal/notifications/orders/{order_id}/presence": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Order Presence */
        get: operations["getOrderPresence"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/internal/notifications/telegram-links": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Telegram Link */
        post: operations["createTelegramLink"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/internal/notifications/telegram-links/{consumer_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Telegram Link */
        get: operations["getTelegramLink"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/internal/notifications/channels/{channel}/credentials": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Put Channel Credentials */
        put: operations["putChannelCredentials"];
        post?: never;
        /** Delete Channel Credentials */
        delete: operations["deleteChannelCredentials"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** ActivityItem */
        ActivityItem: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            /** Actor */
            actor: string | null;
            /** Action */
            action: string;
            /** Tenant Id */
            tenant_id: string | null;
            /** Tenant Name */
            tenant_name: string | null;
            target_type: components["schemas"]["ActivityTarget"] | null;
            /** Target Id */
            target_id: string | null;
            outcome: components["schemas"]["ActivityOutcome"] | null;
            /** Operation Status */
            operation_status: string | null;
            /** Error Code */
            error_code: string | null;
            /** Correlation Id */
            correlation_id: string;
        };
        /**
         * ActivityOutcome
         * @enum {string}
         */
        ActivityOutcome: "succeeded" | "accepted" | "rejected" | "failed";
        /** ActivityPage */
        ActivityPage: {
            /** Items */
            items: components["schemas"]["ActivityItem"][];
            /** Next Cursor */
            next_cursor: string | null;
        };
        /**
         * ActivityTarget
         * @enum {string}
         */
        ActivityTarget: "channel" | "panel_user" | "operator";
        /** CatalogVersionList */
        CatalogVersionList: {
            /** Items */
            items: components["schemas"]["CatalogVersionSummary"][];
        };
        /** CatalogVersionRequest */
        CatalogVersionRequest: {
            /** Base Version */
            base_version: number;
            /** States */
            states?: components["schemas"]["StateChange"][];
            /** Notes */
            notes?: string | null;
        };
        /** CatalogVersionSummary */
        CatalogVersionSummary: {
            /** Version */
            version: number;
            /** Base Version */
            base_version?: number | null;
            /** Active */
            active: boolean;
            /**
             * Source
             * @enum {string}
             */
            source: "base" | "custom";
            /** Created By */
            created_by?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Notes */
            notes?: string | null;
        };
        /**
         * Channel
         * @enum {string}
         */
        Channel: "pedidosya" | "rappi" | "mercado_libre" | "glovo" | "uber_eats" | "cabify";
        /** ChannelAddRequest */
        ChannelAddRequest: {
            channel: components["schemas"]["Channel"];
        };
        /**
         * ChannelChangeAction
         * @enum {string}
         */
        ChannelChangeAction: "add" | "remove" | "connect" | "disconnect";
        /** ChannelChangeList */
        ChannelChangeList: {
            /** Items */
            items: components["schemas"]["ChannelChangeView"][];
        };
        /**
         * ChannelChangeStatus
         * @enum {string}
         */
        ChannelChangeStatus: "queued" | "running" | "incomplete" | "succeeded" | "cancelled";
        /** ChannelChangeView */
        ChannelChangeView: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            channel: components["schemas"]["Channel"];
            action: components["schemas"]["ChannelChangeAction"];
            status: components["schemas"]["ChannelChangeStatus"];
            /** Failed Step */
            failed_step: string | null;
            /** Error Code */
            error_code: string | null;
            /** Requested By */
            requested_by: string;
            /** Last Requested By */
            last_requested_by: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Finished At */
            finished_at: string | null;
        };
        /** ChannelConnectionState */
        ChannelConnectionState: {
            environment: components["schemas"]["ConnectionEnvironment"];
            status: components["schemas"]["ConnectionStatus"];
            /** Error Code */
            error_code: string | null;
        };
        /** ChannelCredentialsRequest */
        ChannelCredentialsRequest: {
            /** Actor Id */
            actor_id: string;
            /** Credentials */
            credentials: components["schemas"]["SmtpCredentials"] | components["schemas"]["TwilioCredentials"] | components["schemas"]["TelegramCredentials"];
        };
        /** ChannelPublicConfig */
        ChannelPublicConfig: {
            /** Channel */
            channel: string;
            /** Configured */
            configured: boolean;
            /** Sender */
            sender?: string | null;
        };
        /** ChannelRemovalImpact */
        ChannelRemovalImpact: {
            /**
             * Pending Deliveries
             * @description Null if Convoy does not answer.
             */
            pending_deliveries: number | null;
        };
        /** ChannelSourceConfigRequest */
        ChannelSourceConfigRequest: {
            /** Hmac Secret */
            hmac_secret: string;
            /**
             * Expected Configured At
             * @description The date that the operator was seeing. It is only checked if it is sent.
             */
            expected_configured_at?: string | null;
        };
        /** ChannelSourceConfigView */
        ChannelSourceConfigView: {
            /** Tenant Id */
            tenant_id: string;
            channel: components["schemas"]["Channel"];
            status: components["schemas"]["SourceConfigStatus"];
            /** Webhook Url */
            webhook_url: string;
            /** Hmac Secret Configured */
            hmac_secret_configured: boolean;
            verifier?: components["schemas"]["HmacVerifier"] | null;
            /** Idempotency Key Locations */
            idempotency_key_locations?: string[];
            retry_policy?: components["schemas"]["RetryPolicy"] | null;
            /** Source Id */
            source_id?: string | null;
            /** Endpoint Id */
            endpoint_id?: string | null;
            /** N8N Workflow Id */
            n8n_workflow_id?: string | null;
            /** Configured At */
            configured_at?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** ChannelState */
        ChannelState: {
            channel: components["schemas"]["Channel"];
            credential_status: components["schemas"]["CredentialStatus"];
            /** Webhook Url */
            webhook_url?: string | null;
            ingestion_status?: components["schemas"]["SourceConfigStatus"] | null;
            /**
             * Template Version
             * @description Null in the older channels, until the next reconciliation.
             */
            template_version?: string | null;
            /** @description Null if the channel uses the test format. */
            connection?: components["schemas"]["ChannelConnectionState"] | null;
        };
        /** CleanupInfo */
        CleanupInfo: {
            /** Status */
            status: string;
            /** Retryable */
            retryable: boolean;
            /** Started At */
            started_at?: string | null;
            /** Finished At */
            finished_at?: string | null;
        };
        /** ComponentReferences */
        ComponentReferences: {
            /** Keygate Customer Id */
            keygate_customer_id?: string | null;
            /** Keygate License Id */
            keygate_license_id?: string | null;
            /** Convoy Project Id */
            convoy_project_id?: string | null;
            /** N8N Credential Id */
            n8n_credential_id?: string | null;
            /** Medusa Instance Id */
            medusa_instance_id?: string | null;
            /** Medusa Database Name */
            medusa_database_name?: string | null;
            /** Redis Db Index */
            redis_db_index?: number | null;
        };
        /**
         * ConnectionEnvironment
         * @enum {string}
         */
        ConnectionEnvironment: "sandbox" | "production";
        /**
         * ConnectionRequest
         * @description Everything, also to replace only one value: what is stored is never shown.
         */
        ConnectionRequest: {
            environment: components["schemas"]["ConnectionEnvironment"];
            /** Country */
            country: string;
            /** Store Id */
            store_id: string;
            /** Client Id */
            client_id: string;
            /** Client Secret */
            client_secret: string;
            /**
             * Chain Id
             * @description Only of PedidosYa.
             */
            chain_id?: string | null;
            /**
             * Webhook Secret
             * @description Only of PedidosYa. The one of its portal.
             */
            webhook_secret?: string | null;
            /**
             * Expected Configured At
             * @description The date that the operator was seeing. Null if there was no connection.
             */
            expected_configured_at: string | null;
        };
        /**
         * ConnectionStatus
         * @enum {string}
         */
        ConnectionStatus: "connecting" | "connected" | "credentials_rejected";
        /** ConnectionView */
        ConnectionView: {
            channel: components["schemas"]["Channel"];
            /**
             * Webhook Url
             * @description Where the channel sends its notices.
             */
            webhook_url: string;
            /**
             * Countries
             * @description Where this channel can be connected.
             */
            countries: string[];
            /** @description Null if there is no connection. */
            status: components["schemas"]["ConnectionStatus"] | null;
            environment: components["schemas"]["ConnectionEnvironment"] | null;
            /** Country */
            country: string | null;
            /** Store Id */
            store_id: string | null;
            /** Chain Id */
            chain_id: string | null;
            /**
             * Error Code
             * @description Of the last check. Null if it was right.
             */
            error_code: string | null;
            /** Checked At */
            checked_at: string | null;
            /** Configured At */
            configured_at: string | null;
            /** @description The one that has not finished. */
            change: components["schemas"]["ChannelChangeView"] | null;
        };
        /**
         * CredentialStatus
         * @enum {string}
         */
        CredentialStatus: "pending_credentials" | "configured";
        /** DeliveryAccepted */
        DeliveryAccepted: {
            /** Transaction Id */
            transaction_id: string;
        };
        /** DeliveryContent */
        DeliveryContent: {
            /** Subject */
            subject?: string | null;
            /** Body */
            body: string;
            /** Action Url */
            action_url?: string | null;
        };
        /** DeliveryRecipient */
        DeliveryRecipient: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "order" | "consumer" | "merchant";
            /** Id */
            id: string;
            /** Email */
            email?: string | null;
            /** Phone */
            phone?: string | null;
            /** Telegram Chat Id */
            telegram_chat_id?: string | null;
        };
        /** DeliveryRequest */
        DeliveryRequest: {
            /**
             * Delivery Id
             * Format: uuid
             */
            delivery_id: string;
            /** Attempt */
            attempt: number;
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            /**
             * Event Type
             * @enum {string}
             */
            event_type: "order.created" | "order.status_changed" | "order.cancelled" | "ingestion.failed" | "channel.action_failed" | "channel.credentials_rejected" | "channel.test";
            /**
             * Channel
             * @enum {string}
             */
            channel: "in_app" | "email" | "sms" | "telegram";
            recipient: components["schemas"]["DeliveryRecipient"];
            content: components["schemas"]["DeliveryContent"];
        };
        /** DeliveryResult */
        DeliveryResult: {
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "delivered" | "failed_transient" | "failed_permanent" | "failed_unknown";
            /** Reason */
            reason?: string | null;
        };
        /** GatewayError */
        GatewayError: {
            /** Code */
            code: string;
            /** Message */
            message: string;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /** HealthCheck */
        HealthCheck: {
            /** Component */
            component: string;
            /** Status */
            status: string;
            /**
             * Checked At
             * Format: date-time
             */
            checked_at: string;
            /** Latency Ms */
            latency_ms?: number | null;
            /** Error Code */
            error_code?: string | null;
        };
        /** HealthCheckList */
        HealthCheckList: {
            /** Items */
            items: components["schemas"]["HealthCheck"][];
        };
        /** HmacVerifier */
        HmacVerifier: {
            /** Header */
            header: string;
            /** Hash */
            hash: string;
            /** Encoding */
            encoding: string;
        };
        /** IngestionAlert */
        IngestionAlert: {
            /** Id */
            id: string;
            /** Order Id */
            order_id: string;
            channel: components["schemas"]["Channel"];
            /** External Order Id */
            external_order_id: string;
            /** Event Id */
            event_id: string;
            /** Raw Status */
            raw_status: string;
            /** Canonical Status */
            canonical_status: string;
            /**
             * Detected At
             * Format: date-time
             */
            detected_at: string;
            /** Resolved At */
            resolved_at?: string | null;
        };
        /** IngestionAlertList */
        IngestionAlertList: {
            /** Items */
            items: components["schemas"]["IngestionAlert"][];
            /** Next Cursor */
            next_cursor?: string | null;
        };
        /** InitialUser */
        InitialUser: {
            /**
             * Email
             * Format: email
             */
            email: string;
            role: components["schemas"]["PanelUserRole"];
        };
        /**
         * LicenseAction
         * @enum {string}
         */
        LicenseAction: "suspend" | "reactivate";
        /**
         * LicenseAuditAction
         * @enum {string}
         */
        LicenseAuditAction: "issue" | "suspend" | "reactivate" | "change_plan" | "revoke";
        LicenseAuditDetails: {
            [key: string]: unknown;
        };
        /** LicenseAuditEntry */
        LicenseAuditEntry: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Operation Id */
            operation_id?: string | null;
            action: components["schemas"]["LicenseAuditAction"];
            outcome: components["schemas"]["LicenseAuditOutcome"];
            /** Actor */
            actor: string;
            /** Reason */
            reason?: string | null;
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            details: components["schemas"]["LicenseAuditDetails"];
        };
        /**
         * LicenseAuditOutcome
         * @enum {string}
         */
        LicenseAuditOutcome: "requested" | "succeeded" | "incomplete" | "rejected" | "failed";
        /** LicenseAuditPage */
        LicenseAuditPage: {
            /** Items */
            items: components["schemas"]["LicenseAuditEntry"][];
            /** Next Cursor */
            next_cursor?: string | null;
        };
        /**
         * LicenseOperationStatus
         * @enum {string}
         */
        LicenseOperationStatus: "queued" | "running" | "incomplete" | "succeeded";
        /** LicenseOperationStepView */
        LicenseOperationStepView: {
            step_key: components["schemas"]["LicenseStep"];
            status: components["schemas"]["LicenseStepStatus"];
            /** Attempts */
            attempts: number;
            /** Error Code */
            error_code?: string | null;
            /** Finished At */
            finished_at?: string | null;
        };
        /** LicenseOperationView */
        LicenseOperationView: {
            /**
             * Operation Id
             * Format: uuid
             */
            operation_id: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            action: components["schemas"]["LicenseAction"];
            status: components["schemas"]["LicenseOperationStatus"];
            /** Reason */
            reason?: string | null;
            /** Requested By */
            requested_by: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Finished At */
            finished_at?: string | null;
            /** Steps */
            steps: components["schemas"]["LicenseOperationStepView"][];
        };
        /**
         * LicenseReading
         * @description State in Keygate at `checked_at`. It never includes the license key.
         */
        LicenseReading: {
            /**
             * Status
             * @enum {string}
             */
            status: "active" | "suspended" | "revoked" | "expired" | "canceled" | "other" | "missing" | "unavailable";
            /** Plan Code */
            plan_code?: string | null;
            /**
             * Checked At
             * Format: date-time
             */
            checked_at: string;
        };
        /**
         * LicenseStep
         * @description In suspension order. A reactivation runs them backwards and ends with the health check.
         * @enum {string}
         */
        LicenseStep: "keygate_license" | "ingress_routes" | "convoy_endpoints" | "n8n_workflows" | "medusa_access" | "health_check";
        /**
         * LicenseStepStatus
         * @enum {string}
         */
        LicenseStepStatus: "pending" | "succeeded" | "failed";
        /** LoginRequest */
        LoginRequest: {
            /** Email */
            email: string;
            /** Password */
            password: string;
            /** Code */
            code?: string | null;
        };
        /** MfaConfirmRequest */
        MfaConfirmRequest: {
            /** Code */
            code: string;
        };
        /** MfaConfirmResponse */
        MfaConfirmResponse: {
            session: components["schemas"]["SessionResponse"];
            /** Recovery Codes */
            recovery_codes: string[];
        };
        /** MfaSetupResponse */
        MfaSetupResponse: {
            /** Secret */
            secret: string;
            /** Otpauth Uri */
            otpauth_uri: string;
        };
        /** OperatorCreateRequest */
        OperatorCreateRequest: {
            /**
             * Email
             * Format: email
             */
            email: string;
            role: components["schemas"]["OperatorRole"];
        };
        /** OperatorList */
        OperatorList: {
            /** Items */
            items: components["schemas"]["OperatorView"][];
        };
        /**
         * OperatorRole
         * @enum {string}
         */
        OperatorRole: "admin" | "read";
        /**
         * OperatorStatus
         * @enum {string}
         */
        OperatorStatus: "active" | "disabled";
        /** OperatorUpdateRequest */
        OperatorUpdateRequest: {
            role: components["schemas"]["OperatorRole"];
            status: components["schemas"]["OperatorStatus"];
            expected_role: components["schemas"]["OperatorRole"];
            expected_status: components["schemas"]["OperatorStatus"];
        };
        /** OperatorView */
        OperatorView: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Email */
            email: string;
            role: components["schemas"]["OperatorRole"];
            status: components["schemas"]["OperatorStatus"];
            /** Setup Pending */
            setup_pending: boolean;
            /** Locked */
            locked: boolean;
            /** Last Login At */
            last_login_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
        };
        /**
         * OperatorWithPassword
         * @description The password is not stored, so it cannot be shown again.
         */
        OperatorWithPassword: {
            operator: components["schemas"]["OperatorView"];
            /** Temporary Password */
            temporary_password: string;
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
        };
        /** OrderPresence */
        OrderPresence: {
            /** Online */
            online: boolean;
        };
        /** OrderStateCatalog */
        OrderStateCatalog: {
            /** Tenant Id */
            tenant_id: string;
            /** Version */
            version: number;
            /** Base Version */
            base_version?: number | null;
            /** Active */
            active: boolean;
            /**
             * Source
             * @enum {string}
             */
            source: "base" | "custom";
            /** Created By */
            created_by?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Notes */
            notes?: string | null;
            /** States */
            states: components["schemas"]["StateDefinition"][];
            /** Transitions */
            transitions: components["schemas"]["StateTransition"][];
        };
        /**
         * PanelUser
         * @description `pending` until the user changes the temporary password.
         */
        PanelUser: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Email */
            email: string;
            role: components["schemas"]["PanelUserRole"];
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "active" | "revoked";
            /** Password Expires At */
            password_expires_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Revoked At */
            revoked_at: string | null;
        };
        /** PanelUserCreateRequest */
        PanelUserCreateRequest: {
            /**
             * Email
             * Format: email
             */
            email: string;
            role: components["schemas"]["PanelUserRole"];
        };
        /** PanelUserList */
        PanelUserList: {
            /** Limit */
            limit: number;
            /** Items */
            items: components["schemas"]["PanelUser"][];
        };
        /**
         * PanelUserRole
         * @enum {string}
         */
        PanelUserRole: "admin" | "write" | "read";
        /** PanelUserRoleRequest */
        PanelUserRoleRequest: {
            role: components["schemas"]["PanelUserRole"];
            expected_role: components["schemas"]["PanelUserRole"];
        };
        /**
         * PanelUserWithPassword
         * @description The password is not stored, so it cannot be shown again.
         */
        PanelUserWithPassword: {
            user: components["schemas"]["PanelUser"];
            /** Temporary Password */
            temporary_password: string;
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
        };
        /** PasswordSetupRequest */
        PasswordSetupRequest: {
            /** New Password */
            new_password: string;
        };
        /** Plan */
        Plan: {
            /** Code */
            code: string;
            /**
             * Max Sources
             * @description Null if the plan has no valid limit.
             */
            max_sources: number | null;
        };
        /** PlanChangeRequest */
        PlanChangeRequest: {
            /** Plan Code */
            plan_code: string;
            /** Expected Plan Code */
            expected_plan_code?: string | null;
        };
        /** PlanList */
        PlanList: {
            /** Items */
            items: components["schemas"]["Plan"][];
        };
        /** ProvisioningAttemptDetail */
        ProvisioningAttemptDetail: {
            /** Attempt Id */
            attempt_id: string;
            /** Tenant Id */
            tenant_id: string;
            /** Status */
            status: string;
            /** Cleanup Status */
            cleanup_status: string;
            /** Current Step */
            current_step?: string | null;
            /** Failed Step */
            failed_step?: string | null;
            /** Error Code */
            error_code?: string | null;
            /** Error Message */
            error_message?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Started At */
            started_at?: string | null;
            /** Finished At */
            finished_at?: string | null;
            /** Cleanup Started At */
            cleanup_started_at?: string | null;
            /** Cleanup Finished At */
            cleanup_finished_at?: string | null;
            cleanup: components["schemas"]["CleanupInfo"];
            /** Steps */
            steps?: components["schemas"]["ProvisioningStep"][];
            /** Resources */
            resources?: components["schemas"]["ProvisioningResource"][];
            /** Health Checks */
            health_checks?: components["schemas"]["HealthCheck"][];
        };
        /** ProvisioningAttemptList */
        ProvisioningAttemptList: {
            /** Items */
            items: components["schemas"]["ProvisioningAttemptSummary"][];
        };
        /** ProvisioningAttemptSummary */
        ProvisioningAttemptSummary: {
            /** Attempt Id */
            attempt_id: string;
            /** Tenant Id */
            tenant_id: string;
            /** Status */
            status: string;
            /** Cleanup Status */
            cleanup_status: string;
            /** Current Step */
            current_step?: string | null;
            /** Failed Step */
            failed_step?: string | null;
            /** Error Code */
            error_code?: string | null;
            /** Error Message */
            error_message?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Started At */
            started_at?: string | null;
            /** Finished At */
            finished_at?: string | null;
            /** Cleanup Started At */
            cleanup_started_at?: string | null;
            /** Cleanup Finished At */
            cleanup_finished_at?: string | null;
        };
        /** ProvisioningResource */
        ProvisioningResource: {
            /** Resource Type */
            resource_type: string;
            /** Resource Key */
            resource_key: string;
            /** External Id */
            external_id?: string | null;
            /** Status */
            status: string;
            /** Metadata */
            metadata?: {
                [key: string]: unknown;
            };
        };
        /** ProvisioningStep */
        ProvisioningStep: {
            /** Step Key */
            step_key: string;
            /** Step Order */
            step_order: number;
            /** Status */
            status: string;
            /** Started At */
            started_at?: string | null;
            /** Finished At */
            finished_at?: string | null;
            /** Error Code */
            error_code?: string | null;
            /** Error Message */
            error_message?: string | null;
            /**
             * Attempts
             * @default 0
             */
            attempts: number;
        };
        /** ReactivateRequest */
        ReactivateRequest: {
            /** Reason */
            reason?: string | null;
        };
        /** RetryPolicy */
        RetryPolicy: {
            /** Type */
            type: string;
            /** Duration */
            duration: number;
            /** Retry Count */
            retry_count: number;
        };
        /** SessionOperator */
        SessionOperator: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Email */
            email: string;
            role: components["schemas"]["OperatorRole"];
        };
        /** SessionResponse */
        SessionResponse: {
            stage: components["schemas"]["SessionStage"];
            /** Pending */
            pending: ("password" | "mfa")[];
            operator: components["schemas"]["SessionOperator"];
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
        };
        /**
         * SessionStage
         * @description `setup` can only change the temporary password and enroll the second factor.
         * @enum {string}
         */
        SessionStage: "setup" | "active";
        /** SmtpCredentials */
        SmtpCredentials: {
            /** Host */
            host: string;
            /** Port */
            port: number;
            /**
             * Secure
             * @default true
             */
            secure: boolean;
            /** Username */
            username: string;
            /**
             * Password
             * Format: password
             */
            password: string;
            /**
             * From Email
             * Format: email
             */
            from_email: string;
            /** From Name */
            from_name: string;
        };
        /**
         * SourceConfigStatus
         * @enum {string}
         */
        SourceConfigStatus: "pending_credentials" | "configured" | "disabled";
        /** StateChange */
        StateChange: {
            /** Code */
            code: string;
            /** Label */
            label: string;
            /**
             * Action
             * @enum {string}
             */
            action: "add" | "replace";
            /** After */
            after?: string | null;
            /** Replaces Code */
            replaces_code?: string | null;
        };
        /** StateDefinition */
        StateDefinition: {
            /** Code */
            code: string;
            /** Label */
            label: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "canonical" | "custom";
            /** Is Terminal */
            is_terminal: boolean;
            /** Position */
            position: number;
            /** Replaces Code */
            replaces_code?: string | null;
        };
        /** StateTransition */
        StateTransition: {
            /** From */
            from: string;
            /** To */
            to: string;
        };
        /** SuspendRequest */
        SuspendRequest: {
            /** Reason */
            reason: string;
        };
        /** TelegramCredentials */
        TelegramCredentials: {
            /**
             * Bot Token
             * Format: password
             */
            bot_token: string;
        };
        /** TelegramLink */
        TelegramLink: {
            /** Url */
            url: string;
        };
        /** TelegramLinkRequest */
        TelegramLinkRequest: {
            /**
             * Consumer Id
             * Format: uuid
             */
            consumer_id: string;
        };
        /** TelegramLinkStatus */
        TelegramLinkStatus: {
            /** Linked */
            linked: boolean;
        };
        /** TenantCreateRequest */
        TenantCreateRequest: {
            /** Name */
            name: string;
            /**
             * Country Code
             * @enum {string}
             */
            country_code: "AR" | "CL" | "PE" | "BO";
            /** Plan Code */
            plan_code: string;
            /** Channels */
            channels: components["schemas"]["Channel"][];
            /** Initial Users */
            initial_users?: components["schemas"]["InitialUser"][];
            /** Order States */
            order_states?: components["schemas"]["StateChange"][];
        };
        /** TenantDetail */
        TenantDetail: {
            /** Tenant Id */
            tenant_id: string;
            /** Name */
            name: string;
            /** Slug */
            slug: string;
            /** Country Code */
            country_code: string;
            /** Plan Code */
            plan_code: string;
            status: components["schemas"]["TenantStatus"];
            /** Channels */
            channels: components["schemas"]["ChannelState"][];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            current_attempt: components["schemas"]["ProvisioningAttemptSummary"] | null;
            component_references: components["schemas"]["ComponentReferences"];
            /** Health */
            health: components["schemas"]["HealthCheck"][];
        };
        /** TenantLicenseView */
        TenantLicenseView: {
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            tenant_status: components["schemas"]["TenantStatus"];
            /** Plan Code */
            plan_code: string;
            /** Max Sources */
            max_sources?: number | null;
            /** Enabled Sources */
            enabled_sources: number;
            license: components["schemas"]["LicenseReading"];
            /** Mismatches */
            mismatches: ("license_status" | "license_plan" | "license_missing")[];
            current_operation?: components["schemas"]["LicenseOperationView"] | null;
        };
        /** TenantListItem */
        TenantListItem: {
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Name */
            name: string;
            /** Slug */
            slug: string;
            /** Country Code */
            country_code: string;
            /** Plan Code */
            plan_code: string;
            status: components["schemas"]["TenantStatus"];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Channels Active
             * @description Channels with their secret, except disabled ones.
             */
            channels_active: number;
            /** Channels Total */
            channels_total: number;
        };
        /** TenantName */
        TenantName: {
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Name */
            name: string;
            /** Slug */
            slug: string;
        };
        /** TenantPage */
        TenantPage: {
            /** Items */
            items: components["schemas"]["TenantListItem"][];
            /** Page */
            page: number;
            /** Page Size */
            page_size: number;
            /** Total */
            total: number;
        };
        /** TenantRenameRequest */
        TenantRenameRequest: {
            /** Name */
            name: string;
            /**
             * Expected Name
             * @description The name that the operator was seeing.
             */
            expected_name: string;
        };
        /**
         * TenantStatus
         * @enum {string}
         */
        TenantStatus: "provisioning" | "active" | "provisioning_failed" | "suspended" | "suspending" | "reactivating";
        /** TenantSummary */
        TenantSummary: {
            /** Tenant Id */
            tenant_id: string;
            /** Name */
            name: string;
            /** Slug */
            slug: string;
            /** Country Code */
            country_code: string;
            /** Plan Code */
            plan_code: string;
            status: components["schemas"]["TenantStatus"];
            /** Channels */
            channels: components["schemas"]["ChannelState"][];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            current_attempt: components["schemas"]["ProvisioningAttemptSummary"] | null;
        };
        /** TwilioCredentials */
        TwilioCredentials: {
            /** Account Sid */
            account_sid: string;
            /**
             * Auth Token
             * Format: password
             */
            auth_token: string;
            /** From Number */
            from_number: string;
        };
        /** ValidationError */
        ValidationError: {
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
            /** Input */
            input?: unknown;
            /** Context */
            ctx?: Record<string, never>;
        };
        /** WebhookDelivery */
        WebhookDelivery: {
            /** Event Id */
            event_id: string;
            channel: components["schemas"]["Channel"];
            /** Delivery Id */
            delivery_id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "received" | "delivered" | "failed" | "discarded";
            /** Attempts */
            attempts: number;
            /** Last Error */
            last_error?: string | null;
            /**
             * Received At
             * Format: date-time
             */
            received_at: string;
            /** Delivered At */
            delivered_at?: string | null;
        };
        /** WebhookDeliveryList */
        WebhookDeliveryList: {
            /** Items */
            items: components["schemas"]["WebhookDelivery"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /**
             * Truncated
             * @description There are older ones that are not in any page.
             */
            truncated: boolean;
        };
        /** WebhookMetric */
        WebhookMetric: {
            channel: components["schemas"]["Channel"];
            /** Received */
            received: number;
            /** Delivered */
            delivered: number;
            /** Failed */
            failed: number;
            /**
             * Discarded
             * @description Accepted while the channel was not receiving orders.
             */
            discarded: number;
            /** Retried */
            retried: number;
            /** Last Error */
            last_error?: string | null;
            /**
             * Truncated
             * @description Only the newest were counted, and there are more.
             */
            truncated: boolean;
        };
        /** WebhookMetricsResponse */
        WebhookMetricsResponse: {
            /** Tenant Id */
            tenant_id: string;
            /**
             * From
             * Format: date-time
             */
            from: string;
            /**
             * To
             * Format: date-time
             */
            to: string;
            /** Items */
            items: components["schemas"]["WebhookMetric"][];
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    listPlans: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlanList"];
                };
            };
        };
    };
    listTenants: {
        parameters: {
            query?: {
                search?: string | null;
                country_code?: ("AR" | "CL" | "PE" | "BO") | null;
                plan_code?: string | null;
                status?: components["schemas"]["TenantStatus"] | null;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    createTenant: {
        parameters: {
            query?: never;
            header: {
                /** @description Client-generated UUID used to make tenant creation and retry idempotent. */
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TenantCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getTenant: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    renameTenant: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TenantRenameRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantName"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    checkTenantHealth: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthCheckList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listAttempts: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProvisioningAttemptList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retryProvisioning: {
        parameters: {
            query?: never;
            header: {
                /** @description Client-generated UUID used to make tenant creation and retry idempotent. */
                "Idempotency-Key": string;
            };
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProvisioningAttemptSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getAttempt: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProvisioningAttemptDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retryProvisioningCleanup: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProvisioningAttemptDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listTenantUsers: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PanelUserList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    createTenantUser: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PanelUserCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PanelUserWithPassword"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    revokeTenantUser: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    changeTenantUserRole: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                user_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PanelUserRoleRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PanelUser"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resetTenantUserPassword: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PanelUserWithPassword"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getChannelSourceConfig: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: components["schemas"]["Channel"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelSourceConfigView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    configureChannelSource: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: components["schemas"]["Channel"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelSourceConfigRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelSourceConfigView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    disableChannelSource: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: components["schemas"]["Channel"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelSourceConfigView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    enableChannelSource: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: components["schemas"]["Channel"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelSourceConfigView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getWebhookMetrics: {
        parameters: {
            query?: {
                channel?: components["schemas"]["Channel"] | null;
                from?: string | null;
                to?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WebhookMetricsResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listWebhookDeliveries: {
        parameters: {
            query?: {
                channel?: components["schemas"]["Channel"] | null;
                status?: ("received" | "delivered" | "failed" | "discarded") | null;
                event_id?: string | null;
                from?: string | null;
                to?: string | null;
                cursor?: string | null;
                limit?: number;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WebhookDeliveryList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listIngestionAlerts: {
        parameters: {
            query?: {
                channel?: components["schemas"]["Channel"] | null;
                resolved?: boolean | null;
                cursor?: string | null;
                limit?: number;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["IngestionAlertList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getOrderStateCatalog: {
        parameters: {
            query?: {
                version?: number | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderStateCatalog"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    createOrderStateCatalogVersion: {
        parameters: {
            query?: never;
            header?: {
                "Idempotency-Key"?: string | null;
            };
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CatalogVersionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderStateCatalog"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listOrderStateCatalogVersions: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CatalogVersionList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getLicense: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantLicenseView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    suspendTenant: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SuspendRequest"];
            };
        };
        responses: {
            /** @description El tenant ya estaba suspendido. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantLicenseView"];
                };
            };
            /** @description Operación en curso. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LicenseOperationView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reactivateTenant: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ReactivateRequest"] | null;
            };
        };
        responses: {
            /** @description El tenant ya estaba activo. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantLicenseView"];
                };
            };
            /** @description Operación en curso. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LicenseOperationView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    changeTenantPlan: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlanChangeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantLicenseView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getLicenseOperation: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                operation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LicenseOperationView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retryLicenseOperation: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                operation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LicenseOperationView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listLicenseAudit: {
        parameters: {
            query?: {
                cursor?: string | null;
                limit?: number;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LicenseAuditPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    addChannel: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelAddRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelChangeView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    removeChannel: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: components["schemas"]["Channel"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelChangeView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getChannelRemovalImpact: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: components["schemas"]["Channel"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelRemovalImpact"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listChannelChanges: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelChangeList"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retryChannelChange: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                change_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelChangeView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getChannelConnection: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: "rappi" | "pedidosya";
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConnectionView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    connectChannel: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: "rappi" | "pedidosya";
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConnectionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelChangeView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    disconnectChannel: {
        parameters: {
            query?: {
                /** @description Also with orders that nobody finished. */
                confirm_open_orders?: boolean;
            };
            header?: never;
            path: {
                tenant_id: string;
                channel: "rappi" | "pedidosya";
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelChangeView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    checkChannelConnection: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                channel: "rappi" | "pedidosya";
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConnectionView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listOperators: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OperatorList"];
                };
            };
        };
    };
    createOperator: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OperatorCreateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OperatorWithPassword"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    updateOperator: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                operator_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OperatorUpdateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OperatorView"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resetOperatorAccess: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                operator_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OperatorWithPassword"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    listActivity: {
        parameters: {
            query?: {
                tenant_id?: string | null;
                actor?: string | null;
                from?: string | null;
                /** @description Sin incluir ese instante. */
                to?: string | null;
                cursor?: string | null;
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ActivityPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    login: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LoginRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    getSession: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
        };
    };
    logout: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    setupPassword: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PasswordSetupRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    setupMfa: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MfaSetupResponse"];
                };
            };
        };
    };
    confirmMfa: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MfaConfirmRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MfaConfirmResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    sendDelivery: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DeliveryRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeliveryAccepted"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Bad Gateway */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
    getDeliveryResult: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                delivery_id: string;
                attempt: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeliveryResult"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
    getOrderPresence: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderPresence"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
    createTelegramLink: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TelegramLinkRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TelegramLink"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
    getTelegramLink: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                consumer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TelegramLinkStatus"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
    putChannelCredentials: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: "email" | "sms" | "telegram";
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelCredentialsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelPublicConfig"];
                };
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Bad Gateway */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
    deleteChannelCredentials: {
        parameters: {
            query: {
                actor_id: string;
            };
            header?: never;
            path: {
                channel: "email" | "sms" | "telegram";
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Unauthorized */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
            /** @description Bad Gateway */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GatewayError"];
                };
            };
        };
    };
}
