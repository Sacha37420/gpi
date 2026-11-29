/**
 * Policy - Define access control rules for UI components
 *
 * Usage:
 * ```typescript
 * // Simple role-based policy
 * export const adminPolicy = new Policy({ roles: ['admin'] });
 *
 * // Multiple roles (OR by default)
 * export const managerPolicy = new Policy({ roles: ['admin', 'manager'] });
 *
 * // Multiple roles with AND operator
 * export const superUserPolicy = new Policy({ roles: ['admin', 'verified'], operator: 'AND' });
 *
 * // Custom check function
 * export const customPolicy = new Policy({
 *     check: (user) => user.roles.includes('admin') || user.department === 'IT'
 * });
 *
 * // Combine policies
 * export const combinedPolicy = Policy.any([adminPolicy, managerPolicy]);
 * export const strictPolicy = Policy.all([adminPolicy, verifiedPolicy]);
 * ```
 */

export interface User {
    roles?: string[];           // Mapped from roleActifList for compatibility
    roleActifList?: string[];   // Original field from UserService
    [key: string]: any;
}

export interface PolicyConfig {
    /** Required roles (uses OR by default, AND if operator is 'AND') */
    roles?: string[];

    /** Operator for role matching: 'OR' (any role) or 'AND' (all roles) */
    operator?: 'OR' | 'AND';

    /** Custom check function for complex conditions */
    check?: (user: User | null) => boolean;

    /** Invert the result (NOT) */
    negate?: boolean;
}

export class Policy {
    private config: PolicyConfig;

    constructor(config: PolicyConfig) {
        this.config = {
            operator: 'OR',
            negate: false,
            ...config
        };
    }

    /**
     * Evaluate the policy against a user
     */
    evaluate(user: User | null): boolean {
        let result = false;

        // Custom check takes precedence
        if (this.config.check) {
            result = this.config.check(user);
        }
        // Role-based check
        else if (this.config.roles && this.config.roles.length > 0) {
            // Support both 'roles' (mapped) and 'roleActifList' (original)
            const userRoles = user?.roles ?? user?.roleActifList ?? [];

            if (this.config.operator === 'AND') {
                // User must have ALL roles
                result = this.config.roles.every(role => userRoles.includes(role));
            } else {
                // User must have ANY role (OR)
                result = this.config.roles.some(role => userRoles.includes(role));
            }
        }
        // No roles and no check = allow (public)
        else {
            result = true;
        }

        // Apply negation if configured
        return this.config.negate ? !result : result;
    }

    /**
     * Create a policy that passes if ANY of the given policies pass
     */
    static any(policies: Policy[]): Policy {
        return new Policy({
            check: (user) => policies.some(p => p.evaluate(user))
        });
    }

    /**
     * Create a policy that passes only if ALL given policies pass
     */
    static all(policies: Policy[]): Policy {
        return new Policy({
            check: (user) => policies.every(p => p.evaluate(user))
        });
    }

    /**
     * Create a policy that inverts another policy
     */
    static not(policy: Policy): Policy {
        return new Policy({
            check: (user) => !policy.evaluate(user)
        });
    }

    /**
     * Quick helper: requires authentication (any role)
     */
    static authenticated(): Policy {
        return new Policy({
            check: (user) => user !== null && user !== undefined
        });
    }

    /**
     * Quick helper: requires specific role(s)
     */
    static hasRoles(roles: string[], operator: 'OR' | 'AND' = 'OR'): Policy {
        return new Policy({ roles, operator });
    }
}

// --- Predefined policies ---

/** Requires user to be authenticated */
export const authenticatedPolicy = Policy.authenticated();

/** Always allows access (public) */
export const publicPolicy = new Policy({ check: () => true });

/** Always denies access */
export const denyPolicy = new Policy({ check: () => false });
