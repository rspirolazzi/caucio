export interface paths {
    "/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ingresar */
        post: operations["openSession"];
        /** Cerrar esta sesión */
        delete: operations["closeSession"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/sessions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Cerrar todas las sesiones propias */
        delete: operations["closeAllSessions"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Cuenta propia y nombre del comercio */
        get: operations["getMe"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/me/password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Cambiar la contraseña propia */
        put: operations["changeMyPassword"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/me/preferences": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Leer correo y sonido */
        get: operations["getMyPreferences"];
        /** Cambiar correo y sonido */
        put: operations["setMyPreferences"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar, filtrar y buscar pedidos */
        get: operations["listOrders"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders/filters": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Canales y estados para filtrar */
        get: operations["getOrderFilters"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders/{order_id}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        /** Detalle, historial y próximos estados */
        get: operations["getOrder"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders/{order_id}/transitions": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cambiar el estado */
        post: operations["transitionOrder"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders/{order_id}/channel-actions": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Aceptar, rechazar o cancelar un pedido de un canal conectado
         * @description Se responde antes de avisarle al canal. El resultado queda en `channel_action`.
         */
        post: operations["decideWithChannel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders/{order_id}/channel-actions/{action_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
                action_id: string;
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Volver a avisarle al canal lo que no se pudo */
        post: operations["retryChannelAction"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/orders/{order_id}/tracking-link": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Obtener el enlace de seguimiento, y crearlo si no existe */
        post: operations["getTrackingLink"];
        /** Anular el enlace; el siguiente pedido emite otro */
        delete: operations["revokeTrackingLink"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/customers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar y buscar compradores */
        get: operations["listCustomers"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/customers/{customer_id}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                customer_id: components["parameters"]["customer_id"];
            };
            cookie?: never;
        };
        /** Comprador con la primera página de sus pedidos */
        get: operations["getCustomer"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/notices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Avisos propios y cantidad sin leer */
        get: operations["listNotices"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/notices/read": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Marcar avisos como leídos */
        post: operations["markNoticesRead"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/order-states": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Flujo vigente */
        get: operations["getOrderStates"];
        put?: never;
        /** Guardar una versión nueva del flujo */
        post: operations["changeOrderStates"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/order-states/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ver cómo quedaría el flujo, sin guardar */
        post: operations["previewOrderStates"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/users": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Usuarios del comercio, también los revocados */
        get: operations["listUsers"];
        put?: never;
        /** Agregar o recuperar un usuario */
        post: operations["createUser"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/users/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: components["parameters"]["user_id"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Revocar */
        delete: operations["revokeUser"];
        options?: never;
        head?: never;
        /** Cambiar el rol */
        patch: operations["changeUserRole"];
        trace?: never;
    };
    "/users/{user_id}/temporary-password": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: components["parameters"]["user_id"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Generar otra contraseña temporal */
        post: operations["resetUserPassword"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/notification-channels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Canales de aviso a compradores, sin secretos */
        get: operations["listNotificationChannels"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/notification-channels/{channel}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Pausar o reanudar */
        patch: operations["setNotificationChannelEnabled"];
        trace?: never;
    };
    "/notification-channels/{channel}/credentials": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        get?: never;
        /** Cargar o reemplazar credenciales */
        put: operations["saveNotificationCredentials"];
        post?: never;
        /** Eliminar credenciales */
        delete: operations["deleteNotificationCredentials"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/notification-channels/{channel}/test-message": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Enviar una prueba */
        post: operations["testNotificationChannel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/deliveries": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Envíos a compradores */
        get: operations["listDeliveries"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        Error: {
            code: string;
            /** @description En inglés y para registros. La aplicación muestra el texto de code */
            message: string;
        };
        /** @enum {string} */
        Role: "admin" | "write" | "read";
        LoginRequest: {
            email: string;
            password: string;
            /** @enum {string} */
            client: "web" | "android";
        };
        Session: {
            me: components["schemas"]["Me"];
            /** @description Solo con client android. En la web va en la cookie */
            token: string | null;
        };
        Me: {
            /** Format: uuid */
            id: string;
            email: string;
            role: components["schemas"]["Role"];
            must_change_password: boolean;
            merchant_name: string;
        };
        PasswordChange: {
            current_password: string;
            new_password: string;
        };
        Preferences: {
            email_enabled: boolean;
            sound_enabled: boolean;
        };
        State: {
            code: string;
            label: string;
            /** @enum {string} */
            kind: "canonical" | "custom";
            is_terminal: boolean;
        };
        StateRef: {
            code: string;
            label: string;
        };
        OrderSummary: {
            id: string;
            reference: string;
            channel: string | null;
            status: components["schemas"]["StateRef"];
            customer_name: string | null;
            /** @description Decimal como texto */
            total: string | null;
            currency: string | null;
            /** Format: date-time */
            created_at: string;
            /** @description Estado del canal sin reconocer o distinto del actual */
            needs_review: boolean;
            /**
             * Format: date-time
             * @description Vencimiento para responder. Nulo si ya se respondió o el canal no tiene
             */
            respond_by: string | null;
            /**
             * Format: date-time
             * @description Hora programada
             */
            scheduled_for: string | null;
            /** @description Esta persona puede aceptarlo o rechazarlo ahora */
            can_answer: boolean;
            /** @description La última decisión que se tomó con el canal */
            channel_action: null | (components["schemas"]["ChannelAction"] & {
                can_retry: boolean;
            });
        };
        ChannelAction: {
            /** Format: uuid */
            id: string;
            /** @enum {string} */
            kind: "accept" | "reject" | "cancel" | "ready" | "dispatched";
            /** @enum {string} */
            status: "pending" | "sending" | "confirmed" | "refused" | "failed" | "obsolete";
            /** @description Falso si el canal no tiene esa acción o no se enteró */
            notified: boolean;
            minutes: number | null;
            /** @description Código. La aplicación tiene su texto */
            reason: string | null;
            author: string | null;
            error_code: string | null;
            /** Format: date-time */
            created_at: string;
            /** Format: date-time */
            finished_at: string | null;
        };
        ChannelReasons: {
            reasons: {
                code: string;
                needs_items: boolean;
            }[];
        };
        ChannelOptions: {
            accept: {
                /** @description Nulo si el canal no usa un tiempo */
                minutes: {
                    suggested: number;
                    min: number;
                    max: number;
                } | null;
            } | null;
            reject: null | components["schemas"]["ChannelReasons"];
            cancel: null | components["schemas"]["ChannelReasons"];
        };
        ChannelDecision: {
            /** @enum {string} */
            kind: "accept" | "reject" | "cancel";
            /** Format: uuid */
            idempotency_key: string;
            /** @description Solo al aceptar */
            minutes?: number;
            /** @description Al rechazar o cancelar */
            reason?: string;
            /** @description Si el motivo los pide */
            item_ids?: string[];
        };
        OrderPage: {
            items: components["schemas"]["OrderSummary"][];
            next_cursor: string | null;
        };
        OrderFilters: {
            channels: string[];
            states: components["schemas"]["StateRef"][];
        };
        OrderDetail: components["schemas"]["OrderSummary"] & {
            items: {
                /** @description El del canal */
                id: string | null;
                title: string;
                quantity: number;
                unit_price: string | null;
                options: {
                    [key: string]: unknown;
                } | null;
            }[];
            customer: {
                id: string | null;
                name: string | null;
                email: string | null;
                phone: string | null;
                address: {
                    [key: string]: unknown;
                } | null;
            } | null;
            /** @description Lo que informó el canal sobre la entrega. Un dato ausente no se informó */
            fulfilment: ({
                pickup_code?: string;
                /** @enum {string} */
                delivery_by?: "channel" | "merchant" | "customer";
                comments?: string;
                /** @description Importe a cobrar al entregar */
                collect_amount?: number;
                /** @description Quién canceló. Código del canal */
                cancelled_by?: string;
                /** @description Código del canal */
                cancel_reason?: string;
            } & {
                [key: string]: unknown;
            }) | null;
            raw_status: string | null;
            /** @description Lo último que informó el canal. Con conexión real, solo si hay que revisarlo */
            channel_status: components["schemas"]["StateRef"] | null;
            status_unknown: boolean;
            /** Format: date-time */
            channel_created_at: string | null;
            /** @description Vacío para read, con el pedido cerrado o mientras se decide con el canal */
            next_states: components["schemas"]["StateRef"][];
            history: {
                from: components["schemas"]["StateRef"] | null;
                to: components["schemas"]["StateRef"];
                /** @description Correo de la persona. Nulo si fue el canal */
                author: string | null;
                source: string;
                /** Format: date-time */
                occurred_at: string;
            }[];
            /** @description Lo que se decide con el canal. Nulo si no hay una conexión real o para read */
            channel_options: null | components["schemas"]["ChannelOptions"];
            /** @description Las decisiones anteriores a la última, de la más nueva a la más vieja */
            channel_history: components["schemas"]["ChannelAction"][];
        };
        TransitionRequest: {
            /** @description El estado que la persona estaba viendo */
            from_status: string;
            to_status: string;
            /** Format: uuid */
            idempotency_key: string;
        };
        TrackingLink: {
            /** Format: uri */
            url: string;
            /** Format: date-time */
            expires_at: string | null;
        };
        Customer: {
            /** Format: uuid */
            id: string;
            name: string | null;
            email: string | null;
            phone: string | null;
            channel: string | null;
            order_count: number;
            /** Format: date-time */
            last_order_at: string;
        };
        CustomerPage: {
            items: components["schemas"]["Customer"][];
            next_cursor: string | null;
        };
        CustomerDetail: components["schemas"]["Customer"] & {
            orders: components["schemas"]["OrderSummary"][];
        };
        Notice: {
            /** Format: uuid */
            id: string;
            /** @enum {string} */
            type: "order.created" | "order.cancelled" | "order.expiring" | "order.modified" | "ingestion.failed" | "channel.action_failed" | "channel.credentials_rejected";
            order_id: string | null;
            order_reference: string | null;
            channel: string | null;
            /** @description Código. La aplicación tiene su texto */
            reason: string | null;
            count: number | null;
            /** Format: date-time */
            occurred_at: string;
            read: boolean;
        };
        NoticePage: {
            items: components["schemas"]["Notice"][];
            next_cursor: string | null;
            unread: number;
        };
        /** @description Los indicados, o todos hasta el que la persona llegó a ver */
        NoticesRead: {
            ids: string[];
        } | {
            /** Format: uuid */
            up_to: string;
        };
        UnreadCount: {
            unread: number;
        };
        StateFlow: {
            /** @description En la vista previa es la versión de partida */
            version: number;
            states: components["schemas"]["FlowState"][];
        };
        FlowState: components["schemas"]["State"] & {
            /** @description Nombre del estado original en cuyo lugar está */
            replaces: string | null;
        };
        StateChange: {
            /** @constant */
            action: "add";
            label: string;
            after: string;
        } | {
            /** @constant */
            action: "replace";
            label: string;
            replaces: string;
        } | {
            /** @constant */
            action: "remove";
            /** @description Solo un estado propio */
            code: string;
        };
        StateFlowPreview: {
            base_version: number;
            change: components["schemas"]["StateChange"];
        };
        StateFlowChange: {
            base_version: number;
            change: components["schemas"]["StateChange"];
            /** Format: uuid */
            request_id: string;
        };
        User: {
            /** Format: uuid */
            id: string;
            email: string;
            role: components["schemas"]["Role"];
            /** @enum {string} */
            status: "pending" | "active" | "revoked";
            /** Format: date-time */
            password_expires_at: string | null;
            /** Format: date-time */
            created_at: string;
            /** Format: date-time */
            revoked_at: string | null;
        };
        UserList: {
            items: components["schemas"]["User"][];
            limit: number;
        };
        UserCreate: {
            email: string;
            role: components["schemas"]["Role"];
        };
        UserRoleChange: {
            role: components["schemas"]["Role"];
            expected_role: components["schemas"]["Role"];
        };
        UserWithPassword: {
            user: components["schemas"]["User"];
            /** @description No se puede volver a consultar */
            temporary_password: string;
        };
        Channel: {
            /** @enum {string} */
            channel: "in_app" | "email" | "sms" | "telegram";
            is_configured: boolean;
            is_enabled: boolean;
            sender?: string | null;
            /**
             * Format: date-time
             * @description Nulo si el canal nunca se configuró
             */
            updated_at: string | null;
        };
        ChannelList: {
            items: components["schemas"]["Channel"][];
        };
        ChannelEnabled: {
            is_enabled: boolean;
        };
        Credentials: components["schemas"]["ChannelCredentials"];
        TestMessage: {
            destination: string;
        };
        TestResult: {
            /** Format: uuid */
            delivery_id: string;
            status: components["schemas"]["DeliveryStatus"];
            reason?: string | null;
        };
        /** @enum {string} */
        DeliveryStatus: "pending" | "sent" | "delivered" | "failed" | "expired" | "suspended" | "disabled" | "unavailable";
        BuyerDelivery: {
            /** Format: uuid */
            id: string;
            event_type: string;
            order_id: string | null;
            /** @description Número que conoce el comercio */
            order_reference: string | null;
            destination_masked: string | null;
            /** @enum {string} */
            channel: "in_app" | "email" | "sms" | "telegram" | "none";
            status: components["schemas"]["DeliveryStatus"];
            attempts: number;
            reason: string | null;
            /** Format: date-time */
            occurred_at: string;
            /** Format: date-time */
            updated_at: string;
        };
        DeliveryPage: {
            items: components["schemas"]["BuyerDelivery"][];
            next_cursor: string | null;
        };
        SmtpCredentials: {
            host: string;
            port: number;
            /** @default true */
            secure: boolean;
            username: string;
            password: string;
            /** Format: email */
            from_email: string;
            from_name: string;
        };
        TwilioCredentials: {
            account_sid: string;
            auth_token: string;
            from_number: string;
        };
        TelegramCredentials: {
            bot_token: string;
        };
        ChannelCredentials: components["schemas"]["SmtpCredentials"] | components["schemas"]["TwilioCredentials"] | components["schemas"]["TelegramCredentials"];
    };
    responses: {
        /** @description INVALID_CREDENTIALS al ingresar o cambiar la contraseña; UNAUTHORIZED sin sesión válida */
        Unauthorized: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description FORBIDDEN, PASSWORD_CHANGE_REQUIRED, INVALID_ORIGIN o TENANT_SUSPENDED */
        Forbidden: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description No existe en este comercio */
        NotFound: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description ORDER_CHANGED, STATE_CATALOG_VERSION_CONFLICT, STATE_KEY_CONFLICT, MAX_USERS_REACHED, USER_ALREADY_EXISTS, STALE_DATA, LAST_ADMIN o el canal no está configurado */
        Conflict: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description El enlace ya no está disponible */
        Gone: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description Datos inválidos o INVALID_STATE_TRANSITION */
        Invalid: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description Límite de intentos por dirección. Lo responde Traefik, sin cuerpo JSON */
        TooMany: {
            headers: {
                [name: string]: unknown;
            };
            content?: never;
        };
        /** @description PROVIDER_REJECTED o CREDENTIALS_REJECTED; el proveedor no aceptó la operación */
        ProviderRejected: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description Un servicio necesario no responde o no está configurado */
        Unavailable: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
    };
    parameters: {
        order_id: string;
        /** @description Texto a buscar, codificado como en una dirección (`encodeURIComponent`). No va en la dirección porque puede ser el nombre, el correo o el teléfono de un comprador, y las direcciones quedan en los registros */
        search: string;
        customer_id: string;
        user_id: string;
        channel: "email" | "sms" | "telegram";
    };
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    openSession: {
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
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Session"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            429: components["responses"]["TooMany"];
        };
    };
    closeSession: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Listo */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    closeAllSessions: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Listo */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    getMe: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Me"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    changeMyPassword: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PasswordChange"];
            };
        };
        responses: {
            /** @description Listo */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            422: components["responses"]["Invalid"];
        };
    };
    getMyPreferences: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Preferences"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    setMyPreferences: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Preferences"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Preferences"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Invalid"];
        };
    };
    listOrders: {
        parameters: {
            query?: {
                status?: string[];
                channel?: string[];
                from?: string;
                to?: string;
                limit?: number;
                cursor?: string;
            };
            header?: {
                /** @description Texto a buscar, codificado como en una dirección (`encodeURIComponent`). No va en la dirección porque puede ser el nombre, el correo o el teléfono de un comprador, y las direcciones quedan en los registros */
                "X-Search"?: components["parameters"]["search"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderPage"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Invalid"];
        };
    };
    getOrderFilters: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderFilters"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    getOrder: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderDetail"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    transitionOrder: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TransitionRequest"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderDetail"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
        };
    };
    decideWithChannel: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelDecision"];
            };
        };
        responses: {
            /** @description Guardado, y en camino al canal */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderDetail"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            410: components["responses"]["Gone"];
            422: components["responses"]["Invalid"];
        };
    };
    retryChannelAction: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
                action_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description En camino otra vez */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OrderDetail"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            410: components["responses"]["Gone"];
        };
    };
    getTrackingLink: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrackingLink"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            410: components["responses"]["Gone"];
            503: components["responses"]["Unavailable"];
        };
    };
    revokeTrackingLink: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                order_id: components["parameters"]["order_id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Listo */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    listCustomers: {
        parameters: {
            query?: {
                limit?: number;
                cursor?: string;
            };
            header?: {
                /** @description Texto a buscar, codificado como en una dirección (`encodeURIComponent`). No va en la dirección porque puede ser el nombre, el correo o el teléfono de un comprador, y las direcciones quedan en los registros */
                "X-Search"?: components["parameters"]["search"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CustomerPage"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Invalid"];
        };
    };
    getCustomer: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                customer_id: components["parameters"]["customer_id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CustomerDetail"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    listNotices: {
        parameters: {
            query?: {
                limit?: number;
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NoticePage"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Invalid"];
        };
    };
    markNoticesRead: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NoticesRead"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UnreadCount"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Invalid"];
        };
    };
    getOrderStates: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StateFlow"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    changeOrderStates: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StateFlowChange"];
            };
        };
        responses: {
            /** @description Correcto */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StateFlow"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
        };
    };
    previewOrderStates: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StateFlowPreview"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StateFlow"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
        };
    };
    listUsers: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserList"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    createUser: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UserCreate"];
            };
        };
        responses: {
            /** @description Correcto */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserWithPassword"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
        };
    };
    revokeUser: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: components["parameters"]["user_id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Listo */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
        };
    };
    changeUserRole: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: components["parameters"]["user_id"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UserRoleChange"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["User"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
        };
    };
    resetUserPassword: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: components["parameters"]["user_id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserWithPassword"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    listNotificationChannels: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChannelList"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    setNotificationChannelEnabled: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelEnabled"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Channel"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
        };
    };
    saveNotificationCredentials: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChannelCredentials"];
            };
        };
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Channel"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
            502: components["responses"]["ProviderRejected"];
            503: components["responses"]["Unavailable"];
        };
    };
    deleteNotificationCredentials: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Listo */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            502: components["responses"]["ProviderRejected"];
            503: components["responses"]["Unavailable"];
        };
    };
    testNotificationChannel: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                channel: components["parameters"]["channel"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TestMessage"];
            };
        };
        responses: {
            /** @description Correcto */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TestResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Invalid"];
            503: components["responses"]["Unavailable"];
        };
    };
    listDeliveries: {
        parameters: {
            query?: {
                order_id?: string;
                /** @description Se puede repetir */
                status?: components["schemas"]["DeliveryStatus"][];
                limit?: number;
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Correcto */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeliveryPage"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Invalid"];
        };
    };
}
