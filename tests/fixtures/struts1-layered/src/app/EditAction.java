package app;
public class EditAction extends BaseAction {
    protected ActionForward doExecute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        new OrderServiceImpl().save(q.getParameter("id"));
        return m.findForward("ok");
    }
}
