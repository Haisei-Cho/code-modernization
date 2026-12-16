<%@ page contentType="text/html; charset=UTF-8" %>
<%@ include file="/pages/common/header.jsp" %>
<jsp:include page="footer.jsp"/>
<jsp:include page="<%= request.getParameter("panel") %>"/>
<form action="/order/list.do?method=cancel"></form>
