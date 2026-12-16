package shop.web;

import shop.util.Audit;

/** Template method: every action is audited and checked, then does its own work. */
public abstract class BaseAction {
    public String execute(String id) {
        Audit.write(getClass().getName());
        check();
        return doExecute(id);
    }

    private void check() {
        permission();
    }

    protected void permission() {
    }

    protected abstract String doExecute(String id);
}
