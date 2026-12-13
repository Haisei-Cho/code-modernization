package app;

import org.apache.struts.actions.DispatchAction;
import org.apache.struts.action.*;

public class OrderAction extends DispatchAction {
    public ActionForward cancel(ActionMapping mapping, ActionForm form, javax.servlet.http.HttpServletRequest request,
                                javax.servlet.http.HttpServletResponse response) throws Exception {
        if (!isTokenValid(request, true)) {
            return mapping.findForward("form");
        }
        return mapping.findForward("done");
    }

    public ActionForward form(ActionMapping mapping, ActionForm form, javax.servlet.http.HttpServletRequest request,
                              javax.servlet.http.HttpServletResponse response) throws Exception {
        saveToken(request);
        return mapping.findForward("form");
    }
}
